import re
import time
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass, field
from threading import Lock, RLock
from typing import Any, Callable, Iterator
from urllib.parse import urlencode, urljoin

from bs4 import BeautifulSoup
from curl_cffi import requests

BASE_URL = "https://app.uff.br/graduacao/quadrodehorarios"
IMPERSONATE = "chrome120"
CACHE_TTL_SECONDS = 300
CACHE_STALE_IF_ERROR_SECONDS = 3600
CACHE_MAX_ENTRIES = 64
HTML_CACHE_TTL_SECONDS = 15
MAX_PAGES = 20
# Keep the public catalog crawl bounded; the app currently supports one course only.
MAX_CATALOG_PAGES = 50
SESSION_TTL_SECONDS = 1200

DEFAULT_FILTERS = {
    "anoSemestre": "20262",
    "cursoFerias": "",
    "departamento": "",
    "curriculo": "",
    "termo": "",
    "professor": "",
    "localidade": "1",
    "modalidade": "",
    "turno": "",
    "curso": "31",
}

FILTER_QUERY_KEYS = {
    "anoSemestre": "q[anosemestre_eq]",
    "cursoFerias": "q[curso_ferias_eq]",
    "departamento": "q[disciplina_cod_departamento_eq]",
    "curriculo": "q[disciplina_disciplinas_curriculos_idcurriculo_eq]",
    "termo": "q[disciplina_nome_or_disciplina_codigo_cont]",
    "professor": "q[por_professor]",
    "localidade": "q[idlocalidade_eq]",
    "modalidade": "q[idturmamodalidade_eq]",
    "turno": "q[idturno_eq]",
    "curso": "q[vagas_turma_curso_idcurso_eq]",
}

ALIASES = {
    "anoSemestre": ("anoSemestre", "anosemestre", "semester", "q[anosemestre_eq]"),
    "cursoFerias": ("cursoFerias", "ferias", "vacation", "q[curso_ferias_eq]"),
    "departamento": ("departamento", "department", "q[disciplina_cod_departamento_eq]"),
    "curriculo": (
        "curriculo",
        "curriculum",
        "q[disciplina_disciplinas_curriculos_idcurriculo_eq]",
    ),
    "termo": (
        "termo",
        "disciplina",
        "query",
        "search",
        "term",
        "q[disciplina_nome_or_disciplina_codigo_cont]",
    ),
    "professor": ("professor", "docente", "teacher", "q[por_professor]"),
    "localidade": ("localidade", "location", "q[idlocalidade_eq]"),
    "modalidade": ("modalidade", "modality", "q[idturmamodalidade_eq]"),
    "turno": ("turno", "shift", "q[idturno_eq]"),
    "curso": ("curso", "course", "idcurso", "q[vagas_turma_curso_idcurso_eq]"),
}

REQUEST_HEADERS = {
    "user-agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36"
    ),
    "accept-language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
}

DAYS = (
    ("segunda", "Segunda", "horario-segunda"),
    ("terca", "Terça", "horario-terca"),
    ("quarta", "Quarta", "horario-quarta"),
    ("quinta", "Quinta", "horario-quinta"),
    ("sexta", "Sexta", "horario-sexta"),
    ("sabado", "Sábado", "horario-sabado"),
)


class UffError(RuntimeError):
    pass


def clean_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").replace("\xa0", " ")).strip()


def provided_value(source: dict[str, Any], names: tuple[str, ...]) -> Any:
    for name in names:
        if name in source:
            return source[name]
    return None


def normalize_filters(raw: dict[str, Any] | None = None) -> dict[str, str]:
    raw = raw or {}
    filters: dict[str, str] = {}
    for key, fallback in DEFAULT_FILTERS.items():
        value = provided_value(raw, ALIASES[key])
        filters[key] = fallback if value is None else str(value)
    return filters


def build_search_params(filters: dict[str, Any] | None = None, page: int = 1) -> dict[str, str]:
    normalized = normalize_filters(filters)
    params = {"button": ""}
    if page > 1:
        params["page"] = str(page)
    for filter_key, query_key in FILTER_QUERY_KEYS.items():
        params[query_key] = normalized.get(filter_key, "")
    return params


def build_search_url(filters: dict[str, Any] | None = None, page: int = 1) -> str:
    return f"{BASE_URL}/?{urlencode(build_search_params(filters, page))}"


def to_minutes(value: str) -> int:
    hour, minute = value.split(":")
    return int(hour) * 60 + int(minute)


def split_tooltip_list(value: str) -> list[str]:
    return [clean_text(item) for item in re.split(r"\s*,\s*", clean_text(value)) if clean_text(item)]


def parse_tooltip_info(raw_title: str | None) -> dict[str, list[str]]:
    normalized = clean_text(
        re.sub(r"(&lt;|<)br\s*/?(&gt;|>)", "\n", raw_title or "", flags=re.I)
    )
    professors_match = re.search(
        r"Professor\(es\):\s*([\s\S]*?)(?:Curso\(s\) com vagas:|$)",
        normalized,
        flags=re.I,
    )
    courses_match = re.search(r"Curso\(s\) com vagas:\s*([\s\S]*)$", normalized, flags=re.I)
    return {
        "professors": split_tooltip_list(professors_match.group(1) if professors_match else ""),
        "seatCourses": split_tooltip_list(courses_match.group(1) if courses_match else ""),
    }


def parse_meetings(day_key: str, day_label: str, text: str) -> list[dict[str, Any]]:
    meetings = []
    for start, end in re.findall(r"(\d{2}:\d{2})\s*-\s*(\d{2}:\d{2})", text):
        meetings.append(
            {
                "day": day_key,
                "dayLabel": day_label,
                "start": start,
                "end": end,
                "startMinutes": to_minutes(start),
                "endMinutes": to_minutes(end),
            }
        )
    return meetings


def parse_select(soup: BeautifulSoup, selector: str) -> list[dict[str, Any]]:
    items = []
    for option in soup.select(f"{selector} option"):
        value = option.get("value", "")
        label = clean_text(option.get_text(" "))
        if label or value:
            items.append(
                {
                    "value": value,
                    "label": label,
                    "selected": option.has_attr("selected"),
                    "disabled": option.has_attr("disabled"),
                }
            )
    return items


def parse_updated_at(soup: BeautifulSoup) -> str | None:
    match = re.search(r"Atualizado em:\s*([0-9/:\s-]+)", clean_text(soup.select_one("footer")))
    return clean_text(match.group(1)) if match else None


def parse_options(html: str) -> dict[str, Any]:
    soup = BeautifulSoup(html, "html.parser")
    return {
        "updatedAt": parse_updated_at(soup),
        "semesters": parse_select(soup, "#q_anosemestre_eq"),
        "departments": parse_select(soup, "#q_disciplina_cod_departamento_eq"),
        "shifts": parse_select(soup, "#q_idturno_eq"),
        "localities": parse_select(soup, "#q_idlocalidade_eq"),
        "courses": parse_select(soup, "#q_vagas_turma_curso_idcurso_eq"),
        "curricula": parse_select(soup, "#q_disciplina_disciplinas_curriculos_idcurriculo_eq"),
        "vacation": parse_select(soup, "#q_curso_ferias_eq"),
        "modalities": parse_select(soup, "#q_idturmamodalidade_eq"),
    }


def absolute_url(path: str | None) -> str | None:
    return urljoin(f"{BASE_URL}/", path) if path else None


def parse_rows(html: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "html.parser")
    rows = []
    for row in soup.select("tr[data-anosemestre]"):
        cells = row.find_all("td", recursive=False)
        if len(cells) < 11:
            continue

        code_cell = cells[0]
        name_cell = cells[1]
        first_link = code_cell.find("a")
        detail_url = absolute_url(first_link.get("href") if first_link else None)
        turma_match = re.search(r"/turmas/([^/?#]+)", detail_url or "")
        syllabus_link = cells[-1].select_one(".abrir-ementa")
        syllabus_path = syllabus_link.get("data-path") if syllabus_link else None
        discipline_match = re.search(r"/disciplinas/([^/]+)", syllabus_path or "")
        tooltip = parse_tooltip_info(
            name_cell.get("title") or name_cell.get("data-original-title") or ""
        )

        schedule: dict[str, str] = {}
        meetings: list[dict[str, Any]] = []
        for index, (day_key, day_label, _cell_class) in enumerate(DAYS):
            text = clean_text(cells[5 + index].get_text(" "))
            parsed = parse_meetings(day_key, day_label, text)
            schedule[day_key] = ", ".join(f"{item['start']}-{item['end']}" for item in parsed) if parsed else text
            meetings.extend(parsed)

        code = clean_text(code_cell.get_text(" "))
        class_code = clean_text(cells[2].get_text(" "))
        name_link = name_cell.find("a")
        rows.append(
            {
                "id": turma_match.group(1) if turma_match else f"{code}-{class_code}",
                "turmaId": turma_match.group(1) if turma_match else None,
                "detailUrl": detail_url,
                "disciplineId": discipline_match.group(1) if discipline_match else None,
                "syllabusPath": syllabus_path,
                "anoSemestre": row.get("data-anosemestre"),
                "code": code,
                "name": clean_text(name_link.get_text(" ") if name_link else name_cell.get_text(" ")),
                "classCode": class_code,
                "seats": int(clean_text(cells[3].get_text(" "))) if clean_text(cells[3].get_text(" ")).isdigit() else None,
                "modality": clean_text(cells[4].get_text(" ")),
                "professors": tooltip["professors"],
                "seatCourses": tooltip["seatCourses"],
                "schedule": schedule,
                "meetings": meetings,
            }
        )
    return rows


def parse_pagination(html: str) -> dict[str, Any]:
    soup = BeautifulSoup(html, "html.parser")
    last_page = 1
    for link in soup.select(".pagination a"):
        text = clean_text(link.get_text(" "))
        if text.isdigit():
            last_page = max(last_page, int(text))
        href = link.get("href") or ""
        match = re.search(r"[?&]page=(\d+)", href)
        if match:
            last_page = max(last_page, int(match.group(1)))
    return {"hasNext": bool(soup.select('.pagination a[rel="next"]')), "lastPage": last_page}


def dedupe_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen = set()
    deduped = []
    for row in rows:
        meeting_key = "|".join(
            f"{meeting['day']}-{meeting['start']}-{meeting['end']}" for meeting in row["meetings"]
        )
        key = f"{row.get('turmaId') or ''}:{row['code']}:{row['classCode']}:{meeting_key}"
        if key not in seen:
            seen.add(key)
            deduped.append(row)
    return deduped


@dataclass
class CacheEntry:
    created_at: float
    value: Any
    ttl_seconds: float
    stale_if_error_seconds: float


_MISSING = object()


@dataclass
class _KeySlot:
    lock: Any = field(default_factory=Lock)
    users: int = 0
    attempts_completed: int = 0
    last_attempt_error: Exception | None = None
    last_attempt_value: Any = _MISSING


class UffClient:
    def __init__(self, session: requests.Session | None = None, cookie: str | None = None):
        self.session = session or requests.Session()
        self.cookie = cookie
        self.cache: OrderedDict[str, CacheEntry] = OrderedDict()
        self._cache_lock = Lock()
        self._io_lock = Lock()
        self._key_slots: dict[str, _KeySlot] = {}
        self._cache_max_entries = CACHE_MAX_ENTRIES

    def _get_entry(self, key: str, allow_stale: bool = False) -> CacheEntry | None:
        now = time.monotonic()
        with self._cache_lock:
            entry = self.cache.get(key)
            if entry is None:
                return None

            age = max(0.0, now - entry.created_at)
            stale_deadline = entry.ttl_seconds + entry.stale_if_error_seconds
            if age > stale_deadline:
                self.cache.pop(key, None)
                return None
            if age > entry.ttl_seconds and not allow_stale:
                return None

            self.cache.move_to_end(key)
            return entry

    def _set_entry(
        self,
        key: str,
        value: Any,
        ttl_seconds: float,
        stale_if_error_seconds: float,
    ) -> None:
        entry = CacheEntry(
            created_at=time.monotonic(),
            value=value,
            ttl_seconds=max(0.0, ttl_seconds),
            stale_if_error_seconds=max(0.0, stale_if_error_seconds),
        )
        with self._cache_lock:
            self.cache[key] = entry
            self.cache.move_to_end(key)
            while len(self.cache) > self._cache_max_entries:
                self.cache.popitem(last=False)

    @contextmanager
    def _key_slot(self, key: str) -> Iterator[tuple[_KeySlot, int]]:
        with self._cache_lock:
            slot = self._key_slots.get(key)
            if slot is None:
                slot = _KeySlot()
                self._key_slots[key] = slot
            slot.users += 1
            observed_attempts = slot.attempts_completed

        slot.lock.acquire()
        try:
            yield slot, observed_attempts
        finally:
            slot.lock.release()
            with self._cache_lock:
                slot.users -= 1
                if slot.users == 0 and self._key_slots.get(key) is slot:
                    self._key_slots.pop(key, None)

    def _load_cached(
        self,
        key: str,
        loader: Callable[[], Any],
        *,
        fresh: bool,
        ttl_seconds: float,
        stale_if_error_seconds: float,
    ) -> tuple[Any, str]:
        if not fresh:
            entry = self._get_entry(key)
            if entry is not None:
                return entry.value, "hit"

        with self._key_slot(key) as (slot, observed_attempts):
            # A refresh completed while this caller waited. Reuse that exact
            # attempt even when both callers requested fresh data.
            if slot.attempts_completed > observed_attempts:
                if slot.last_attempt_error is None:
                    return slot.last_attempt_value, "hit"
                stale_entry = self._get_entry(key, allow_stale=True)
                if stale_entry is not None:
                    return stale_entry.value, "stale"
                raise slot.last_attempt_error

            if not fresh:
                entry = self._get_entry(key)
                if entry is not None:
                    return entry.value, "hit"

            # Keep a still-usable fallback near the MRU end while the network
            # request runs; a nested short-lived HTML entry must not evict it.
            self._get_entry(key, allow_stale=True)
            try:
                value = loader()
            except Exception as exc:
                slot.attempts_completed += 1
                slot.last_attempt_error = exc
                slot.last_attempt_value = _MISSING
                stale_entry = self._get_entry(key, allow_stale=True)
                if stale_entry is not None:
                    return stale_entry.value, "stale"
                raise

            self._set_entry(key, value, ttl_seconds, stale_if_error_seconds)
            slot.attempts_completed += 1
            slot.last_attempt_error = None
            slot.last_attempt_value = value
            return value, "loaded"

    def cached(self, key: str, fresh: bool = False) -> Any | None:
        if fresh:
            return None
        entry = self._get_entry(key)
        return entry.value if entry is not None else None

    def set_cached(self, key: str, value: Any) -> None:
        self._set_entry(key, value, CACHE_TTL_SECONDS, CACHE_STALE_IF_ERROR_SECONDS)

    def request_text(self, url: str, accept: str = "text/html,application/xhtml+xml") -> str:
        headers = {**REQUEST_HEADERS, "accept": accept}
        if self.cookie:
            headers["cookie"] = self.cookie
        with self._io_lock:
            response = self.session.get(
                url,
                headers=headers,
                timeout=30,
                allow_redirects=True,
                impersonate=IMPERSONATE,
            )
            status_code = response.status_code
            text = response.text
        if status_code >= 400:
            raise UffError(f"UFF respondeu {status_code} para {url}. {clean_text(text)[:220]}")
        return text

    def request_json(self, url: str) -> Any:
        with self._io_lock:
            response = self.session.get(
                url,
                headers={**REQUEST_HEADERS, "accept": "application/json,text/plain,*/*"},
                timeout=30,
                allow_redirects=True,
                impersonate=IMPERSONATE,
            )
            if response.status_code >= 400:
                raise UffError(
                    f"UFF respondeu {response.status_code} para {url}. "
                    f"{clean_text(response.text)[:220]}"
                )
            return response.json()

    def _search_html(self, url: str, fresh: bool = False) -> str:
        html, _cache_state = self._load_cached(
            f"html:{url}",
            lambda: self.request_text(url),
            fresh=fresh,
            ttl_seconds=HTML_CACHE_TTL_SECONDS,
            stale_if_error_seconds=0,
        )
        return html

    def fetch_options(self, raw_filters: dict[str, Any] | None = None, fresh: bool = False) -> dict[str, Any]:
        filters = normalize_filters(raw_filters)
        cache_key = f"options:{urlencode(filters)}"

        def load() -> dict[str, Any]:
            url = build_search_url(filters, 1)
            html = self._search_html(url, fresh=fresh)
            return {
                "defaults": DEFAULT_FILTERS,
                "filters": filters,
                "sourceUrl": url,
                **parse_options(html),
            }

        parsed, cache_state = self._load_cached(
            cache_key,
            load,
            fresh=fresh,
            ttl_seconds=CACHE_TTL_SECONDS,
            stale_if_error_seconds=CACHE_STALE_IF_ERROR_SECONDS,
        )
        result = {**parsed, "cached": cache_state != "loaded"}
        if cache_state == "stale":
            result["stale"] = True
        return result

    def fetch_curriculos(self, idcurso: str, fresh: bool = False) -> list[dict[str, Any]]:
        normalized_id = str(idcurso or "").strip()
        if not normalized_id:
            return []
        cache_key = f"curriculos:{normalized_id}"

        def load() -> list[dict[str, Any]]:
            url = f"{BASE_URL}/curriculos/filtrar_por_curso.json?{urlencode({'idcurso': normalized_id})}"
            data = self.request_json(url)
            return [
                {
                    "value": str(item.get("idcurriculo")),
                    "label": item.get("identificador"),
                    "idcurriculo": item.get("idcurriculo"),
                    "identificador": item.get("identificador"),
                }
                for item in data
            ]

        curricula, _cache_state = self._load_cached(
            cache_key,
            load,
            fresh=fresh,
            ttl_seconds=CACHE_TTL_SECONDS,
            stale_if_error_seconds=CACHE_STALE_IF_ERROR_SECONDS,
        )
        return curricula

    def fetch_schedules(self, raw_filters: dict[str, Any] | None = None, fresh: bool = False) -> dict[str, Any]:
        filters = normalize_filters(raw_filters)
        cache_key = f"schedules:{urlencode(filters)}"

        def load() -> dict[str, Any]:
            pages = []
            rows = []
            updated_at = None
            for page in range(1, MAX_PAGES + 1):
                url = build_search_url(filters, page)
                # ``fresh`` bypasses the parsed schedules cache, while page 1
                # still observes the short HTML window. This prevents a
                # refresh immediately after fetch_options (or another refresh)
                # from downloading the same large page again. Later pages are
                # deliberately fetched every time.
                html = self._search_html(url) if page == 1 else self.request_text(url)
                page_rows = parse_rows(html)
                pagination = parse_pagination(html)
                rows.extend(page_rows)
                pages.append(
                    {
                        "page": page,
                        "url": url,
                        "count": len(page_rows),
                        "hasNext": pagination["hasNext"],
                    }
                )
                if updated_at is None:
                    updated_at = parse_updated_at(BeautifulSoup(html, "html.parser"))
                if not pagination["hasNext"]:
                    break

            items = dedupe_rows(rows)
            truncated = bool(pages and len(pages) == MAX_PAGES and pages[-1]["hasNext"])
            return {
                "defaults": DEFAULT_FILTERS,
                "filters": filters,
                "sourceUrl": build_search_url(filters, 1),
                "updatedAt": updated_at,
                "pagesFetched": len(pages),
                "pages": pages,
                "truncated": truncated,
                "count": len(items),
                "items": items,
            }

        parsed, cache_state = self._load_cached(
            cache_key,
            load,
            fresh=fresh,
            ttl_seconds=CACHE_TTL_SECONDS,
            stale_if_error_seconds=CACHE_STALE_IF_ERROR_SECONDS,
        )
        result = {**parsed, "cached": cache_state != "loaded"}
        if cache_state == "stale":
            result["stale"] = True
        return result

    def fetch_catalog(
        self,
        semester: str,
        *,
        on_start: Callable[[int], None] | None = None,
        on_progress: Callable[[int, int], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Fetch the bounded, public catalog for CS, without using a user session."""
        filters = {key: "" for key in DEFAULT_FILTERS}
        filters["anoSemestre"] = str(semester)
        filters["curso"] = "31"  # Ciência da Computação (UFF)

        first_html = self.request_text(build_search_url(filters, 1))
        first_pagination = parse_pagination(first_html)
        pages_total = max(1, first_pagination["lastPage"])
        if pages_total > MAX_CATALOG_PAGES:
            raise UffError(f"Catálogo excede o limite seguro de {MAX_CATALOG_PAGES} páginas.")
        if on_start:
            on_start(pages_total)

        pages: list[dict[str, Any]] = []
        rows: list[dict[str, Any]] = []
        for page in range(1, pages_total + 1):
            if should_cancel and should_cancel():
                raise UffError("Coleta do catálogo cancelada.")
            html = first_html if page == 1 else self.request_text(build_search_url(filters, page))
            if page < pages_total:
                time.sleep(1.0)
            page_rows = parse_rows(html)
            rows.extend(page_rows)
            pages.append({"page": page, "count": len(page_rows)})
            if on_progress:
                on_progress(page, pages_total)

        return dedupe_rows(rows), pages


class SessionManager:
    def __init__(self) -> None:
        self._lock = RLock()
        self._client: UffClient | None = None
        self._username: str | None = None
        self._last_login_at: float | None = None
        self._last_login_monotonic: float | None = None
        self._last_error: str | None = None

    def _expired_locked(self) -> bool:
        return bool(
            self._client
            and self._last_login_monotonic is not None
            and time.monotonic() - self._last_login_monotonic > SESSION_TTL_SECONDS
        )

    def _clear_locked(self) -> None:
        self._client = None
        self._username = None
        self._last_login_at = None
        self._last_login_monotonic = None

    def expired(self) -> bool:
        with self._lock:
            return self._expired_locked()

    def status(self) -> dict[str, Any]:
        with self._lock:
            if self._expired_locked():
                self._clear_locked()
            return {
                "authenticated": self._client is not None,
                "username": self._username,
                "lastLoginAt": self._last_login_at,
                "expiresAt": (
                    self._last_login_at + SESSION_TTL_SECONDS
                    if self._last_login_at is not None
                    else None
                ),
                "lastError": self._last_error,
            }

    def current_client(self, public_client: UffClient) -> UffClient:
        with self._lock:
            if self._expired_locked():
                self._clear_locked()
            return self._client or public_client

    def clear(self) -> None:
        with self._lock:
            self._clear_locked()

    def login(
        self,
        username: str,
        password: str,
        remember: bool = False,
    ) -> dict[str, Any]:
        try:
            return self._perform_login(username, password, remember)
        except UffError as exc:
            with self._lock:
                self._last_error = str(exc)
            raise

    def _perform_login(
        self,
        username: str,
        password: str,
        remember: bool = False,
    ) -> dict[str, Any]:
        username = username.strip()
        if not username or not password:
            raise UffError("Usuário e senha são obrigatórios.")

        session = requests.Session()
        client = UffClient(session=session)
        login_response = session.get(
            f"{BASE_URL}/sessions/new",
            headers={**REQUEST_HEADERS, "accept": "text/html,application/xhtml+xml"},
            timeout=30,
            allow_redirects=True,
            impersonate=IMPERSONATE,
        )
        login_page = login_response.text
        soup = BeautifulSoup(login_page, "html.parser")
        form = soup.select_one("#kc-form-login")
        if not form:
            if "Sair" in login_page:
                with self._lock:
                    self._client = client
                    self._username = username
                    self._last_login_at = time.time()
                    self._last_login_monotonic = time.monotonic()
                    self._last_error = None
                return self.status()
            raise UffError("Não encontrei o formulário de login da UFF.")

        action = urljoin(str(login_response.url), form.get("action") or "")
        if not action:
            raise UffError("Formulário de login sem action.")

        payload: dict[str, str] = {}
        for input_tag in form.select("input[name]"):
            name = input_tag.get("name")
            if not name:
                continue
            payload[name] = input_tag.get("value", "")
        payload["username"] = username
        payload["password"] = password
        payload["login"] = payload.get("login") or "Acessar"
        if remember:
            payload["rememberMe"] = "on"
        else:
            payload.pop("rememberMe", None)

        response = session.post(
            action,
            data=payload,
            headers={
                **REQUEST_HEADERS,
                "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "content-type": "application/x-www-form-urlencoded",
                "origin": "https://app.uff.br",
                "referer": str(login_response.url),
            },
            timeout=30,
            allow_redirects=True,
            impersonate=IMPERSONATE,
        )
        html = response.text
        if response.status_code >= 400:
            raise UffError(f"Login respondeu {response.status_code}.")
        if 'id="kc-form-login"' in html or "Nome de usuário" in html and "Senha" in html:
            raise UffError("Login recusado pela UFF. Confira usuário e senha.")

        check_html = client.request_text(f"{BASE_URL}/")
        if "Sair" not in check_html and "openid-connect/logout" not in check_html:
            raise UffError("Login não parece ter criado uma sessão válida no Quadro de Horários.")

        with self._lock:
            self._client = client
            self._username = username
            self._last_login_at = time.time()
            self._last_login_monotonic = time.monotonic()
            self._last_error = None
        return self.status()

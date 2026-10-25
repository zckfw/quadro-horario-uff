import { GraduationCap, LogIn, LogOut, X } from 'lucide-react';
import { useEffect, useMemo, useState, type FormEvent } from 'react';
import {
  getCatalogStatus,
  getOptions,
  getSchedules,
  getSession,
  loginSession,
  logoutSession,
  warmCatalog
} from './api';
import FilterPanel from './components/FilterPanel';
import Planner from './components/Planner';
import ResultsGrid from './components/ResultsGrid';
import { resolveFilters } from './filters';
import { computeConflicts, mergeSelected, restoreSelected, saveSelected } from './schedule';
import { applyScheduleMetadataCache } from './scheduleMetadataCache';
import {
  EMPTY_FILTERS,
  type LoginRequest,
  type Notice,
  type OptionsResponse,
  type ScheduleFilters,
  type ScheduleItem,
  type SchedulesResponse,
  type SessionStatus
} from './types';

const message = (error: unknown) =>
  error instanceof Error ? error.message : 'Ocorreu um erro inesperado.';

export default function App() {
  const [activeView, setActiveView] = useState<'search' | 'schedule'>('search');
  const [busy, setBusy] = useState(true);
  const [sessionLoaded, setSessionLoaded] = useState(false);
  const [showLogin, setShowLogin] = useState(false);
  const [options, setOptions] = useState<OptionsResponse | null>(null);
  const [filters, setFilters] = useState<ScheduleFilters>(EMPTY_FILTERS);
  const [items, setItems] = useState<ScheduleItem[]>([]);
  const [selected, setSelected] = useState<ScheduleItem[]>(restoreSelected);
  const [metadata, setMetadata] = useState<SchedulesResponse | null>(null);
  const [session, setSession] = useState<SessionStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<Notice>(null);
  const [cpf, setCpf] = useState('');
  const [password, setPassword] = useState('');
  const [remember, setRemember] = useState(false);
  const [hasSearched, setHasSearched] = useState(false);
  const [page, setPage] = useState(1);
  const [catalogSync, setCatalogSync] = useState<SchedulesResponse['sync']>();
  const conflicts = useMemo(() => computeConflicts(selected), [selected]);

  function commit(schedules: SchedulesResponse) {
    const authoritative = !schedules.stale;
    const enriched = applyScheduleMetadataCache(schedules, authoritative, {
      observed: !schedules.stale
    });
    setItems(enriched.items);
    setMetadata(enriched);
    setSelected((current) => mergeSelected(current, enriched.items, authoritative));
  }

  useEffect(() => saveSelected(selected), [selected]);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const currentSession = await getSession();
        if (!alive) return;
        setSession(currentSession);
        const loadedOptions = await getOptions();
        if (!alive) return;
        setOptions(loadedOptions);
        const initialFilters = resolveFilters(EMPTY_FILTERS, loadedOptions, false);
        setFilters(initialFilters);
        void warmCatalog(initialFilters.anoSemestre).then(setCatalogSync).catch(() => undefined);
      } catch (loadError) {
        if (alive) {
          const detail = message(loadError);
          setError(detail);
          setNotice({ severity: 'error', message: detail });
        }
      } finally {
        if (alive) {
          setSessionLoaded(true);
          setBusy(false);
        }
      }
    })();
    return () => { alive = false; };
  }, []);

  const updateFilter = <Key extends keyof ScheduleFilters>(
    key: Key,
    value: ScheduleFilters[Key]
  ) => {
    setHasSearched(false);
    setPage(1);
    setItems([]);
    setMetadata(null);
    setCatalogSync(undefined);
    setFilters((current) => ({ ...current, [key]: value }));
  };

  async function search(nextFilters = filters, nextPage = 1) {
    setBusy(true);
    setError(null);
    setHasSearched(true);
    setPage(nextPage);
    try {
      let result = await getSchedules(nextFilters, nextPage);
      setCatalogSync(result.sync);
      while (result.syncing) {
        await new Promise((resolve) => window.setTimeout(resolve, 1200));
        const status = await getCatalogStatus(nextFilters.anoSemestre);
        setCatalogSync(status);
        if (status.status === 'complete' || status.status === 'failed') {
          result = await getSchedules(nextFilters, nextPage);
        }
        if (!result.syncing) break;
      }
      setCatalogSync(result.sync);
      commit(result);
      setSession(await getSession());
    } catch (searchError) {
      const detail = message(searchError);
      setError(detail);
      setNotice({ severity: 'error', message: detail });
    } finally {
      setBusy(false);
    }
  }

  async function login(payload: LoginRequest) {
    setBusy(true);
    try {
      await loginSession(payload);
      const currentSession = await getSession();
      const loadedOptions = await getOptions();
      setSession(currentSession);
      setOptions(loadedOptions);
      setFilters(resolveFilters(EMPTY_FILTERS, loadedOptions, false));
      setPassword('');
      setShowLogin(false);
      setNotice({ severity: 'success', message: 'Sessão UFF conectada.' });
    } catch (loginError) {
      setNotice({ severity: 'error', message: message(loginError) });
    } finally {
      setBusy(false);
    }
  }

  async function logout() {
    setBusy(true);
    try {
      setSession(await logoutSession());
      setOptions(null);
      setItems([]);
      setHasSearched(false);
      setNotice({ severity: 'success', message: 'Sessão UFF encerrada.' });
    } catch (logoutError) {
      setNotice({ severity: 'error', message: message(logoutError) });
    } finally {
      setBusy(false);
    }
  }

  const filterPanel = (
    <FilterPanel
      busy={busy}
      filters={filters}
      options={options}
      onFilterChange={updateFilter}
      onSearch={() => search()}
    />
  );

  function submitLogin(event: FormEvent) {
    event.preventDefault();
    void login({ username: cpf, password, remember });
  }

  function toggleItem(item: ScheduleItem) {
    setSelected((current) => current.some((entry) => entry.id === item.id)
      ? current.filter((entry) => entry.id !== item.id)
      : [...current, item]);
  }

  if (!sessionLoaded) {
    return (
      <div className="auth-gate">
        <p>Carregando o catálogo da UFF…</p>
      </div>
    );
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <small>Universidade Federal Fluminense</small>
          <h1>Quadro de Horários</h1>
        </div>
        <nav className="view-tabs" aria-label="Seções">
          <button
            className={activeView === 'search' ? 'active' : ''}
            onClick={() => setActiveView('search')}
          >
            <GraduationCap size={17} /> Buscar turmas
            {activeView === 'search' && hasSearched && <span>{metadata?.count ?? items.length}</span>}
          </button>
          <button
            className={activeView === 'schedule' ? 'active' : ''}
            onClick={() => setActiveView('schedule')}
          >
            Minha grade <span>{selected.length}</span>
          </button>
        </nav>
        {session?.authenticated ? (
          <button className="button button-ghost auth-action" disabled={busy} onClick={() => void logout()}>
            <LogOut size={16} /> Sair
          </button>
        ) : (
          <button className="button button-ghost auth-action" disabled={busy} onClick={() => setShowLogin(true)}>
            <LogIn size={16} /> Entrar (opcional)
          </button>
        )}
      </header>
      {busy && <div className="progress" />}

      <main className={`page-content ${activeView === 'schedule' ? 'schedule-page' : ''}`}>
        {activeView === 'search' ? (
          <>
            {filterPanel}
            {hasSearched ? (
              <ResultsGrid
                busy={busy}
                error={error}
                items={items}
                selected={selected}
                conflictIds={conflicts.ids}
                metadata={metadata}
                page={page}
                totalPages={metadata?.totalPages || 0}
                syncing={catalogSync}
                onToggle={toggleItem}
                onPageChange={(nextPage) => void search(filters, nextPage)}
              />
            ) : (
              <section className="welcome">
                <div className="welcome-icon"><GraduationCap size={24} /></div>
                <h2>Encontre suas turmas</h2>
                <p>Busque uma matéria de Ciência da Computação e clique em <strong>Buscar turmas</strong>. Depois, adicione as opções à sua grade.</p>
                {catalogSync?.status === 'running' && <small className="catalog-warm-status">Preparando catálogo em segundo plano: {catalogSync.pagesDone || 0}{catalogSync.pagesTotal ? ` de ${catalogSync.pagesTotal}` : ''} páginas.</small>}
              </section>
            )}
          </>
        ) : (
          <Planner
            selected={selected}
            conflicts={conflicts}
            onClear={() => setSelected([])}
            onRemove={(id) => setSelected((current) => current.filter((item) => item.id !== id))}
          />
        )}
      </main>

      {showLogin && <div className="auth-overlay" onClick={(event) => { if (event.target === event.currentTarget) setShowLogin(false); }}><form className="auth-card" onSubmit={submitLogin}>
        <button className="auth-close" type="button" aria-label="Fechar" onClick={() => setShowLogin(false)}><X size={18}/></button>
        <small>Universidade Federal Fluminense</small>
        <h1>Entrar (opcional)</h1>
        <p>A busca usa um catálogo público em cache e não precisa da sua senha UFF.</p>
        <label className="field"><span>CPF</span><input value={cpf} onChange={(event) => setCpf(event.target.value)} autoComplete="username" autoFocus /></label>
        <label className="field"><span>Senha</span><input type="password" value={password} onChange={(event) => setPassword(event.target.value)} autoComplete="current-password" /></label>
        <label className="check"><input type="checkbox" checked={remember} onChange={(event) => setRemember(event.target.checked)} /> Manter sessão</label>
        <button className="button button-primary" disabled={busy || !cpf || !password}><LogIn size={16} /> Entrar</button>
      </form></div>}
      {notice && <button className={`toast ${notice.severity}`} onClick={() => setNotice(null)}>{notice.message}<X size={16} /></button>}
    </div>
  );
}

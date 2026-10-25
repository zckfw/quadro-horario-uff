import os from 'node:os';
import path from 'node:path';
import puppeteer from 'puppeteer-core';

const browser = await puppeteer.launch({
  executablePath: 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
  headless: true,
  args: ['--no-first-run', '--no-default-browser-check', '--disable-background-networking']
});

const page = await browser.newPage();
const browserErrors = [];
page.on('pageerror', (error) => browserErrors.push(error.message));
page.on('console', (message) => {
  if (message.type() === 'error') {
    const location = message.location().url;
    browserErrors.push(location ? `${message.text()} (${location})` : message.text());
  }
});

async function waitForResults() {
  await page.waitForFunction(
    () => document.querySelectorAll('.results-grid article').length > 0,
    { timeout: 30_000 }
  );
  await page.evaluate(() => document.fonts.ready);
}

async function inspect(width, height) {
  await page.setViewport({ width, height, deviceScaleFactor: 1 });
  await page.goto(`http://127.0.0.1:5173/?check=${width}`, {
    waitUntil: 'networkidle0',
    timeout: 30_000
  });
  await page.evaluate(() => {
    localStorage.removeItem('quadroUFF:selected');
    localStorage.removeItem('quadroUFF:schedule-metadata:v1');
  });
  await page.reload({ waitUntil: 'networkidle0', timeout: 30_000 });
  await waitForResults();

  return page.evaluate(() => {
    const rect = (selector) => {
      const element = document.querySelector(selector);
      if (!element) return null;
      const bounds = element.getBoundingClientRect();
      return {
        left: Math.round(bounds.left),
        right: Math.round(bounds.right),
        top: Math.round(bounds.top),
        width: Math.round(bounds.width),
        height: Math.round(bounds.height)
      };
    };
    const cards = [...document.querySelectorAll('.results-grid article')]
      .slice(0, 4)
      .map((card) => {
        const bounds = card.getBoundingClientRect();
        return {
          left: Math.round(bounds.left),
          top: Math.round(bounds.top),
          width: Math.round(bounds.width),
          height: Math.round(bounds.height)
        };
      });
    const firstRowTop = cards[0]?.top;
    return {
      viewportWidth: window.innerWidth,
      aside: rect('aside'),
      main: rect('main'),
      calendar: rect('.calendar-scroll'),
      results: rect('#results'),
      cards,
      cardsInFirstRow: cards.filter((card) => card.top === firstRowTop).length,
      resultCount: document.querySelectorAll('.results-grid article').length
    };
  });
}

try {
  const desktop = await inspect(1920, 1080);
  await page.$eval('#results', (element) => element.scrollIntoView({ block: 'start' }));
  await new Promise((resolve) => setTimeout(resolve, 250));
  await page.screenshot({
    path: path.join(os.tmpdir(), 'quadro-react-cards-verified.png'),
    type: 'png'
  });

  const firstButton = await page.$('.results-grid article button');
  if (!firstButton) throw new Error('Botão do primeiro card não encontrado.');
  await firstButton.click();
  await page.waitForSelector('.calendar-event-content', { timeout: 5_000 });
  const selection = await page.evaluate(() => ({
    saved: JSON.parse(localStorage.getItem('quadroUFF:selected') || '[]').length,
    events: document.querySelectorAll('.calendar-event-content').length,
    removeButtons: [...document.querySelectorAll('.results-grid article button')].filter((button) =>
      button.textContent?.includes('Remover')
    ).length
  }));

  const laptop = await inspect(1366, 900);
  const tablet = await inspect(1024, 900);
  const phone = await inspect(390, 844);
  await page.evaluate(() => {
    const button = [...document.querySelectorAll('button')].find((entry) =>
      entry.textContent?.includes('Filtros')
    );
    button?.click();
  });
  await page.waitForFunction(() => {
    const input = document.querySelector('#term');
    return input && input.getBoundingClientRect().width > 0;
  });
  const mobileDrawer = await page.evaluate(() => {
    const input = document.querySelector('#term');
    const bounds = input?.getBoundingClientRect();
    return { visible: Boolean(bounds && bounds.width > 0 && bounds.height > 0) };
  });

  const report = { desktop, laptop, tablet, phone, selection, mobileDrawer, browserErrors };
  process.stdout.write(`${JSON.stringify(report, null, 2)}\n`);

  const failures = [];
  if (desktop.calendar && 1920 - desktop.calendar.right > 32) failures.push('calendário desktop não chega à direita');
  if (desktop.cardsInFirstRow !== 3) failures.push('desktop não tem três cards por linha');
  if ((desktop.cards[0]?.width || 0) < 450) failures.push('cards desktop menores que 450px');
  if (laptop.cardsInFirstRow !== 3) failures.push('laptop não tem três cards por linha');
  if (tablet.cardsInFirstRow !== 2) failures.push('tablet não tem dois cards por linha');
  if (phone.cardsInFirstRow !== 1) failures.push('celular não tem um card por linha');
  if (!mobileDrawer.visible) failures.push('drawer de filtros não abre no celular');
  if (selection.saved !== 1 || selection.events < 1 || selection.removeButtons !== 1) {
    failures.push('seleção/persistência/calendário não foram atualizados');
  }
  if (browserErrors.length) failures.push('o navegador registrou erros');
  if (failures.length) throw new Error(failures.join('; '));
} finally {
  await browser.close();
}

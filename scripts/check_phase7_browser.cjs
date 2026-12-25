/* Real Chrome smoke test against a disposable local phase 7 deployment. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { performance } = require('node:perf_hooks');
const { chromium } = require(process.env.PHASE07_PLAYWRIGHT_MODULE || 'playwright');

async function run() {
  const base = new URL(process.env.PHASE07_DEMO_URL || 'http://127.0.0.1:18501');
  assert.equal(base.hostname, '127.0.0.1');
  assert.equal(base.protocol, 'http:');
  const password = process.env.MAINTIDOC_PHASE07_FIXTURE_PASSWORD;
  assert(password, 'Set the password of the isolated test accounts.');
  const browser = await chromium.launch({
    executablePath: process.env.PHASE07_BROWSER_EXECUTABLE,
    args: ['--disable-background-networking'],
    headless: true
  });
  const started = performance.now();
  const results = {};
  try {
    const page = await browser.newPage();
    await page.goto(base.href);
    const login = page.getByRole('heading', { name: 'Connexion à MaintiDoc' });
    await login.waitFor();
    assert.equal(await page.getByText('Assistant documentaire', { exact: true }).count(), 0);
    results.unauthenticated_gate = true;

    await page.getByLabel('Adresse e-mail', { exact: true }).fill('requester@example.com');
    await page.getByLabel('Mot de passe', { exact: true }).fill(password);
    await page.getByRole('button', { name: 'Se connecter', exact: true }).click();
    const tickets = page.getByRole('heading', { name: 'Mes tickets', exact: true });
    await tickets.waitFor({ timeout: 20000 });
    await page.reload();
    await tickets.waitFor({ timeout: 20000 });
    const cookies = await page.context().cookies(base.href);
    assert(cookies.some((cookie) => cookie.name.startsWith('maintidoc_session_') && cookie.httpOnly));
    results.session_after_refresh = true;

    await page.getByText('Assistant documentaire', { exact: true }).click();
    await page.getByRole('heading', { name: 'MaintiDoc · Assistant documentaire SAN' }).waitFor();
    await page.getByLabel('Question', { exact: true }).fill('Quel est le rôle du WWPN ?');
    const prompt = performance.now();
    await page.getByRole('button', { name: 'Lancer la demande contrôlée' }).click();
    await page.getByText(/identifiant de port Fibre Channel/i).first().waitFor({ timeout: 25000 });
    await page.getByText('Sources de la réponse', { exact: true }).click();
    await page.getByText(/SAN-MAN-001.*page 3/).first().waitFor({ timeout: 15000 });
    results.answer_with_page_3 = true;
    results.wall_answer_seconds = Math.round(performance.now() - prompt) / 1000;

    await page.getByRole('button', { name: 'Se déconnecter', exact: true }).click();
    await login.waitFor({ timeout: 15000 });
    results.logout_returns_to_login = true;
    const report = { status: 'passed', elapsed_seconds: Math.round(performance.now() - started) / 1000,
      browser: browser.version(), results };
    if (process.argv[2]) fs.writeFileSync(process.argv[2], JSON.stringify(report, null, 2) + '\n');
    console.log(JSON.stringify(report));
  } finally {
    await browser.close();
  }
}

run().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});

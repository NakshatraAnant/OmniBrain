import { expect, type Page, test } from "@playwright/test";

// End-to-end user journeys A–H (section 21 of the build brief) driven through the real UI. Uses a dedicated
// "E2E Test Co" company so the owner's other companies are not touched. Journey G (worker crash recovery) is covered by
// AT-6 / REL-001 because it needs process kills.

const COMPANY = "E2E Test Co";

async function login(page: Page) {
  await page.goto("/login");
  await page.getByRole("button", { name: "Dev login (no passkey)" }).click();
  await page.waitForURL("**/");
}

async function api(page: Page, path: string, init: { method?: string; data?: unknown; headers?: Record<string, string> } = {}) {
  const cookies = await page.context().cookies();
  const csrf = decodeURIComponent(cookies.find((c) => c.name === "ob_csrf")?.value || "");
  const r = await page.request.fetch(`/api${path}`, { method: init.method || (init.data ? "POST" : "GET"), data: init.data,
    headers: { "X-CSRF-Token": csrf, ...(init.headers || {}) } });
  return { status: r.status(), body: await r.json().catch(() => ({})) };
}

async function selectCompany(page: Page) {
  let list = (await api(page, "/v1/companies")).body as any[];
  let c = list.find((x) => x.name === COMPANY);
  if (!c) {
    c = (await api(page, "/v1/companies", { data: { name: COMPANY, industry_pack: "food_d2c", profile: { description: "E2E test company" } } })).body;
    for (const p of ["meta_ads", "email", "hubspot"]) await api(page, `/v1/integrations/${p}/connect`, { data: { company_id: c.id, mode: "mock" } });
    await page.reload();
  }
  await page.getByLabel("Company scope").selectOption({ label: COMPANY });
  return c.id as string;
}

async function ask(page: Page, goal: string) {
  await page.goto("/");
  await page.getByLabel("Company scope").selectOption({ label: COMPANY });
  await page.getByLabel("Instruction", { exact: true }).fill(goal);
  await page.getByRole("form", { name: "New instruction" }).getByRole("button", { name: /^Send/ }).click();
}

test.beforeEach(async ({ page }) => { await login(page); await selectCompany(page); });

test("A — business intelligence: question → specialists → retrieval → verified cited answer", async ({ page }) => {
  await ask(page, "What is the mobile behaviour of the Approval Centre screen?");
  await expect(page.getByText("Task status done")).toBeAttached();
  await expect(page.getByRole("region", { name: "Deliverable" }).or(page.getByText("Deliverable")).first()).toBeVisible();
  await expect(page.getByText(/Push notification deep links/)).toBeVisible();
  await expect(page.getByText(/Sources \(\d+\)/)).toBeVisible();
  await expect(page.getByText("verified").first()).toBeVisible();
});

test("B — document intelligence: upload → ingestion → library → cited answer", async ({ page }) => {
  const marker = `Zebra${Date.now() % 100000}`;
  await page.goto("/knowledge");
  const chooser = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: "Upload document" }).click();
  await (await chooser).setFiles({ name: `${marker}.md`, mimeType: "text/markdown",
    buffer: Buffer.from(`# ${marker} supplier terms\n\nThe ${marker} supplier delivers tiffin boxes every Tuesday and invoices on 30-day terms.\n`) });
  await expect(page.getByText(`${marker}`).first()).toBeVisible();
  await expect.poll(async () => ((await api(page, "/v1/documents")).body as any[]).find((d) => d.title.includes(marker))?.status, { timeout: 90_000 }).toBe("ready");
  await ask(page, `On what day does the ${marker} supplier deliver tiffin boxes?`);
  await expect(page.getByText("Task status done")).toBeAttached();
  await expect(page.getByText(/every Tuesday/).first()).toBeVisible();
});

test("C — business task: plan → tools → verification → artifact → cost and audit", async ({ page }) => {
  await ask(page, "Our contribution margin is 40%. What is the break-even ROAS?");
  await expect(page.getByText("Task status done")).toBeAttached();
  await expect(page.getByText(/break even roas: 2\.5/)).toBeVisible();
  await expect(page.getByText(/computed in sandbox/).first()).toBeVisible();
  await expect(page.getByText(/Artifact [0-9a-f]{8}/)).toBeVisible();
  const audit = (await api(page, "/v1/audit?action=task.completed")).body;
  expect(audit.items.length).toBeGreaterThan(0);
});

test("D — approval-controlled action: policy → approval card → approve → executes once → audited", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Company scope").selectOption({ label: COMPANY });
  await page.getByLabel("Autonomy ceiling").selectOption("C3");
  await page.getByLabel("Instruction", { exact: true }).fill("Send an email to vendor@example.com with subject: Delivery schedule confirming Monday dispatch");
  await page.getByRole("form", { name: "New instruction" }).getByRole("button", { name: /^Send/ }).click();
  const card = page.getByRole("region", { name: "Approval required" });
  await expect(card).toBeVisible();
  await expect(card.getByText("Reversibility")).toBeVisible();
  await expect(card.getByText(/Not reversible once sent/)).toBeVisible();
  await card.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText("Task status done")).toBeAttached();
  await expect(page.getByText(/email\.send.*\(C3\)/).first()).toBeVisible();
  const audit = (await api(page, "/v1/audit?action=approval.approved")).body;
  expect(audit.items.length).toBeGreaterThan(0);
});

test("E — scoped memory: record → retrieve → not visible in another company → edit → delete", async ({ page }) => {
  const fact = `E2E dispatch cut-off is ${17 + (Date.now() % 3)} hundred hours`;
  await page.goto("/memory");
  await page.getByLabel("New memory statement").fill(fact);
  await page.getByRole("button", { name: "Remember" }).click();
  await expect(page.getByRole("row").filter({ hasText: fact })).toBeVisible();
  await ask(page, "What is the E2E dispatch cut-off?");
  await expect(page.getByText("Task status done")).toBeAttached();
  await expect(page.getByText(fact).first()).toBeVisible();
  // another company never sees it
  const others = ((await api(page, "/v1/companies")).body as any[]).filter((c) => c.name !== COMPANY);
  const leak = (await api(page, `/v1/memory?company_id=${others[0].id}&q=E2E%20dispatch`)).body as any[];
  expect(leak.length).toBe(0);
  await page.goto("/memory");
  // edit: a correction creates a new version that supersedes the old one
  const corrected = `${fact} (corrected)`;
  await page.getByRole("row").filter({ hasText: fact }).getByRole("button", { name: "Edit" }).click();
  await page.getByLabel("Edit statement").fill(corrected);
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText(/Corrected — new version supersedes the old/)).toBeVisible();
  const row = page.getByRole("row").filter({ hasText: corrected });
  await expect(row).toBeVisible();
  await row.getByRole("button", { name: "Delete" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Delete" }).click();
  await expect(page.getByText(corrected)).toHaveCount(0);
});

test("F — specialist evaluation: open specialist → run suite → evidence-backed status", async ({ page }) => {
  await page.goto("/specialists/operations");
  await expect(page.getByText("Operations Specialist").first()).toBeVisible();
  await page.getByRole("tab", { name: "Tools & limits" }).click();
  await expect(page.getByText("compute.calculator")).toBeVisible();
  await page.getByRole("button", { name: "Run evaluation suites" }).click();
  await expect(page.getByText(/Started OPS-001, OPS-002/)).toBeVisible();
  await page.getByRole("tab", { name: "Evidence" }).click();
  await expect.poll(async () => ((await api(page, "/v1/evals/results?suite=OPS-002")).body as any[])[0]?.status, { timeout: 90_000 }).toBe("completed");
  // judgement cases are blocked without a live model → specialist must NOT show as verified
  const lvl = ((await api(page, "/v1/specialists")).body as any[]).find((s) => s.id === "operations").level;
  expect(lvl.status).not.toBe("verified");
});

test("H — cost control: budget set → usage visible → exhaustion halts", async ({ page }) => {
  await page.goto("/costs");
  await expect(page.getByText("Month to date")).toBeVisible();
  await page.getByLabel("Budget scope").selectOption({ label: COMPANY });
  await page.getByLabel("Monthly cap USD").fill("100");
  await page.getByRole("button", { name: "Save cap" }).click();
  await expect(page.getByText("Budget saved")).toBeVisible();
  await page.goto("/");
  await page.getByLabel("Company scope").selectOption({ label: COMPANY });
  await page.getByLabel("Task budget USD").fill("0");
  await page.getByLabel("Instruction", { exact: true }).fill("Research the latest market sizing methods");
  await page.getByRole("form", { name: "New instruction" }).getByRole("button", { name: /^Send/ }).click();
  await expect(page.getByText(/budget_exhausted/).first()).toBeVisible();
});

test("Quick switcher: Ctrl+K finds a screen and navigates to it", async ({ page }) => {
  await page.goto("/");
  await page.keyboard.press("Control+k");
  const dialog = page.getByRole("dialog", { name: "Go to screen" });
  await expect(dialog).toBeVisible();
  await dialog.getByLabel("Search screens").fill("audit");
  await page.keyboard.press("Enter");
  await page.waitForURL("**/audit");
  await expect(page.getByRole("heading", { level: 1, name: "Audit Log" })).toBeVisible();
});

test("All 19 screens render without errors", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const c = ((await api(page, "/v1/companies")).body as any[]).find((x) => x.name === COMPANY);
  const p = ((await api(page, "/v1/projects")).body as any[])[0];
  for (const path of ["/", "/dashboard", `/companies/${c.id}`, `/projects/${p.id}`, "/tasks", "/intelligence", "/specialists", "/activity", "/knowledge",
    "/memory", "/approvals", "/tools", "/integrations", "/workflows", "/evals", "/audit", "/costs", "/settings", "/users"]) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
    await expect(page.getByRole("alert").filter({ hasText: /Something failed|Could not/ })).toHaveCount(0);
  }
  expect(errors).toEqual([]);
});

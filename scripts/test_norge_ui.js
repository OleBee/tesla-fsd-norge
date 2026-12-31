// Tester Norge-boksen i alle nedtellingsvisninger uten nettleser.
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const assert = require("assert");
const root = path.resolve(__dirname, "..");
const input = JSON.parse(fs.readFileSync(0, "utf8"));

function decode(s) {
  return s.replace(/<[^>]+>/g, "\n")
    .replace(/&#(\d+);/g, (_, n) => String.fromCharCode(Number(n)))
    .split("\n").map(x => x.trim()).filter(Boolean).join("\n");
}
function inner(markup, attr) {
  const re = new RegExp("<div[^>]*" + attr + "[^>]*>([\\s\\S]*?)</div>");
  const m = markup.match(re);
  return m ? decode(m[1]) : null;
}

const views = [
  ["nedtelling/index.html", false],
  ["en/countdown/index.html", true],
  ["mobil-meny.js", false],
  ["mobil-meny.js", true],
];
const texts = [];

for (const [file, en] of views) {
  const src = fs.readFileSync(path.join(root, file), "utf8");
  const start = src.indexOf(file === "mobil-meny.js" ? "var L = EN ?" : "var STATUS = {");
  const end = src.indexOf("function render(data)", start);
  assert(start >= 0 && end > start, file);
  let now = "2026-12-31T06:41:00Z";
  class FakeDate extends Date {
    constructor(...args) { if (args.length) super(...args); else super(now); }
    static now() { return new Date(now).getTime(); }
  }
  const ctx = { EN: en, Date: FakeDate, Intl, console, URL };
  vm.createContext(ctx);
  vm.runInContext(src.slice(start, end) + "\nthis.api={cardHtml,daysPillHtml,tick,cards};", ctx);
  const api = ctx.api;

  for (const variant of input.variants) {
    const c = Object.assign({}, variant.nb);
    if (en) c.begrunnelse = variant.en;
    now = "2026-12-31T06:41:00Z";
    let markup = api.cardHtml(c, true);
    texts.push({ file, en, text: decode(markup) });
    now = "2027-02-01T12:00:00Z";
    markup = api.cardHtml(c, true);
    texts.push({ file, en, text: decode(markup) });
  }

  const c = Object.assign({}, input.base);
  if (en) c.begrunnelse = input.base_en;
  const cases = [
    ["2026-12-31T06:41:00Z", "2027-04-03", 93],
    ["2026-12-31T22:59:59Z", "2027-01-01", 1],
    ["2026-12-31T23:00:00Z", "2027-01-01", 0],
    ["2027-01-01T23:00:00Z", "2027-01-01", -1],
    ["2027-03-27T22:30:00Z", "2027-03-29", 2],
    ["2027-03-27T23:30:00Z", "2027-03-29", 1],
    ["2027-03-28T21:59:00Z", "2027-03-29", 1],
    ["2027-07-10T22:00:00Z", "2027-07-12", 1],
    ["2027-10-30T22:30:00Z", "2027-11-01", 1],
    ["2027-04-02T21:59:00Z", "2027-04-03", 1]
  ];
  for (const [time, target, expected] of cases) {
    now = time;
    const x = Object.assign({}, c, { estimert_dato: target });
    const badge = inner(api.daysPillHtml(x, true), 'class="nt-days');
    const markup = api.cardHtml(x, true);
    const cd = inner(markup, 'class="nt-norge-cd"');
    assert.notStrictEqual(badge, null);
    assert.strictEqual(badge, cd, file + " " + time);
    if (expected > 0) {
      const want = en
        ? expected + (expected === 1 ? " day until " : " days until ")
        : String(expected) + (expected === 1 ? " dag til " : " dager til ");
      assert(cd.startsWith(want), file + ": " + cd + " != " + want);
    } else if (expected === 0) {
      assert.strictEqual(cd, en ? "The date is today – we are waiting for TAD" : "Datoen er i dag – vi venter på TAD");
    } else {
      assert(cd.includes(en ? "has passed" : "er passert"), cd);
    }
    // Oppdatering ved midnatt uten å laste siden på nytt.
    const elCd = { textContent: cd, getAttribute: () => target };
    const el = { querySelector: q => q === "[data-norge-cd]" ? elCd : null };
    api.cards.length = 0;
    api.cards.push(el);
    now = new Date(new Date(time).getTime() + 86400000).toISOString();
    api.tick();
    assert.strictEqual(elCd.textContent, inner(api.daysPillHtml(x, true), 'class="nt-days'), file + " tick");
    texts.push({ file, en, text: decode(markup) });
  }

  now = "2026-12-31T06:41:00Z";
  let text = decode(api.cardHtml(Object.assign({}, c, {
    estimert_dato: "2027-04-03", estimert_tidligst: "2027-02-23", estimert_senest: "2027-07-11"
  }), true));
  assert(text.includes(en ? "Most likely between 23 February and 11 July 2027" : "Mest sannsynlig mellom 23. februar og 11. juli 2027"), text);
  text = decode(api.cardHtml(Object.assign({}, c, {
    estimert_dato: "2028-01-03", estimert_tidligst: "2027-12-23", estimert_senest: "2028-02-11"
  }), true));
  assert(text.includes(en ? "Most likely between 23 December 2027 and 11 February 2028" : "Mest sannsynlig mellom 23. desember 2027 og 11. februar 2028"), text);

  // Andre land telles fortsatt fra tidligste dato når de har et spenn.
  const other = { iso: "IS", land: "Island", status: "venter på EU-vedtak", metode: "modell",
    modell_type: "eos", estimert_dato: "2027-01-02", estimert_tidligst: "2027-01-02", estimert_senest: "2027-03-01" };
  assert(inner(api.daysPillHtml(other, false), 'class="nt-days').includes("2"));

  // Forsinket daglig kjøring: nettleseren bytter tekst etter norsk midnatt 15./16. januar.
  const pending = Object.assign({}, c, { begrunnelse: en ? input.pending_en : input.pending_nb });
  now = "2027-01-15T22:59:59Z";
  assert(decode(api.cardHtml(pending, true)).includes(en ? "expected in mid-January" : "ventes i midten av januar"));
  now = "2027-01-15T23:00:00Z";
  assert(decode(api.cardHtml(pending, true)).includes(en ? "have not yet been published" : "er ennå ikke publisert"));
}
process.stdout.write(JSON.stringify(texts));

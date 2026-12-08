// agent-session-health panel for herdr: how each coding-agent session is behaving.
// Data comes from `session-health herdr --targets …`, the same core the status line
// uses. install.sh copies this folder to ~/.config/herdr-app/mods/session-health.

import { View, div } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { agents, panes, focused, theme, run, exec } from "herdr";
import { LAUNCHER, DEMO } from "./config.js";

const REFRESH_MS = 3000;
// herdr agent `app` names that have a session-health source adapter.
const SUPPORTED_APPS = ["claude-code", "antigravity"];
// Agents that report no `app` (Antigravity's agy) are known by herdr's program key.
const PROGRAM_TO_APP = { claude: "claude-code", antigravity: "antigravity" };
const appOf = (a) => a.app || PROGRAM_TO_APP[a.program?.key] || null;
const WARN_PCT = 0.5;   // keep in step with context_warn_pct / context_high_pct
const HIGH_PCT = 0.7;
const DEMO_AGENTS = [
  { address: "demo1", space_name: "api-server", tab_name: "1", app: "claude-code" },
  { address: "demo2", space_name: "web-client", tab_name: "2", app: "claude-code" },
  { address: "demo3", space_name: "data-pipeline", tab_name: "1", app: "claude-code" },
];

function tok(n) {
  n = Math.round(n || 0);
  if (n >= 1e6) return (n / 1e6).toFixed(2).replace(/\.00$/, "") + "M";
  if (n >= 1e4) return Math.round(n / 1000) + "k";
  if (n >= 1000) return (n / 1000).toFixed(1) + "k";
  return String(n);
}

function dur(s) {
  s = Math.max(0, Math.floor(s || 0));
  if (s < 60) return s + "s";
  let m = Math.floor(s / 60);
  if (m < 60) return m + "m";
  let h = Math.floor(m / 60); m = m % 60;
  if (h < 24) return h + "h" + String(m).padStart(2, "0") + "m";
  return Math.floor(h / 24) + "d" + (h % 24) + "h";
}

const money = (v) => (typeof v === "number" ? "$" + v.toFixed(2) : "—");

export default class SessionHealth extends View {
  init(_props, cx) {
    this.data = {};          // address -> metrics
    this.selected = null;    // last Claude agent the person focused or clicked
    this.error = null;
    this.width = 300;
    this.at = 0;
    cx.timer.every(REFRESH_MS, (cx) => this.refresh(cx));
    this.refresh(cx);
  }

  supportedAgents() {
    return DEMO ? DEMO_AGENTS : agents().filter((a) => SUPPORTED_APPS.includes(appOf(a)));
  }

  refresh(cx) {
    const list = this.supportedAgents();
    if (!list.length) { this.data = {}; cx.notify(); return; }
    const cwd = {};
    for (const p of panes()) if (p.terminal) cwd[p.terminal] = p.cwd;
    const targets = list.map((a) => ({ t: a.address, app: appOf(a), cwd: cwd[a.address] || null }));
    const args = [...LAUNCHER.slice(1), "herdr", "--targets", JSON.stringify(targets), ...(DEMO ? ["--demo"] : [])];
    cx.spawn(async (cx) => {
      try {
        const r = await exec(LAUNCHER[0], args, { timeout: 10000 });
        if (r.code !== 0) throw new Error(r.stderr.trim().split("\n").pop() || "exit " + r.code);
        const next = {};
        for (const m of JSON.parse(r.stdout)) if (m.t) next[m.t] = m;
        this.data = next;
        this.error = null;
        this.at = Date.now();
      } catch (e) {
        this.error = String(e?.message || e).slice(0, 160);
      }
      cx.notify();
    });
  }

  current(list) {
    const f = DEMO ? null : focused()?.terminal;
    if (f && list.some((a) => a.address === f)) this.selected = f;
    if (!list.some((a) => a.address === this.selected)) this.selected = list[0]?.address ?? null;
    return list.find((a) => a.address === this.selected) ?? null;
  }

  bandColor(t, pct) {
    return pct < WARN_PCT ? t.ansi2 : pct < HIGH_PCT ? t.ansi3 : t.ansi1;
  }

  row(t, label, value, sub) {
    return v_flex().gap(1)
      .child(h_flex().gap(8).items_center()
        .child(div().w(64).flex_shrink_0().text_color(t.dim).text_size(11).child(label))
        .child(div().flex_1().truncate().text_color(t.foreground).child(value)))
      .when(Boolean(sub), (el) => el.child(div().pl(72).text_size(11).text_color(t.muted).truncate().child(sub)));
  }

  // compactPct: where auto-compaction starts (null when the source doesn't know).
  bar(t, pct, compactPct) {
    const W = Math.max(60, this.width - 100);
    const fill = Math.max(2, Math.min(W, Math.round(W * pct)));
    return div().ml(72).w(W).h(6).rounded(3).bg(t.raised).relative()
      .child(div().absolute().left(0).top(0).h(6).w(fill).rounded(3).bg(this.bandColor(t, pct)))
      .when(compactPct != null, (el) => el.child(
        div().absolute().top(-2).left(Math.round(W * Math.min(1, compactPct))).w(1).h(10).bg(t.muted)));
  }

  detail(t, a, m) {
    if (!m) return div().text_color(t.muted).child("Reading session…");
    if (m.error) return div().text_color(t.muted).child(`No transcript found (${m.error}). It appears once this session's status line runs.`);
    const cache = m.warm == null
      ? div().text_color(t.muted).child("○ no replies yet")
      : m.warm
        ? div().text_color(t.ansi2).font_semibold().child(`● warm · ${dur(m.warm_seconds_left)} left`)
        : div().text_color(t.ansi1).font_semibold().child(`○ cold · idle ${dur(m.idle_seconds)}`);
    const pct = m.context_pct || 0;
    const growth = m.growth_per_prompt ? `+${tok(m.growth_per_prompt)}/prompt` + (m.prompts_left != null && m.prompts_left < 1000 ? ` · ~${m.prompts_left} prompts to auto-compact` : "") : m.compact_at ? `auto-compact ≈ ${tok(m.compact_at)}` : null;
    const lastTurn = m.last_cache_read != null ? `last turn: read ${tok(m.last_cache_read)}, wrote ${tok(m.last_cache_write)}${m.last_rebuild ? " (cache rebuilt)" : ""}` : null;
    return v_flex().gap(10)
      .child(this.row(t, "Cache", cache, `TTL ${dur(m.cache_ttl)}${lastTurn ? " · " + lastTurn : ""}`))
      .child(v_flex().gap(4)
        .child(this.row(t, "Context", div().text_color(this.bandColor(t, pct)).child(`${tok(m.context_tokens)} / ${tok(m.context_window)} · ${Math.round(pct * 100)}%`), growth))
        .child(this.bar(t, pct, m.compact_at && m.context_window ? m.compact_at / m.context_window : null)))
      .child(this.row(t, "Cost", `${money(m.cost_usd)}${m.cost_per_hour ? ` · ${money(m.cost_per_hour)}/h` : ""}`, typeof m.cost_usd === "number" ? "as reported by the agent" : "shown once the status line has run"))
      .child(this.row(t, "Cache hits", m.cache_hit_share == null ? "—" : `${Math.round(m.cache_hit_share * 100)}%`,
        m.cold_restarts ? `${m.cold_restarts} cold restart${m.cold_restarts > 1 ? "s" : ""} · ${tok(m.rebuilt_tokens)} re-written` : "no cold restarts"))
      .child(this.row(t, "Activity", `${m.prompts} prompt${m.prompts === 1 ? "" : "s"} · ${m.calls} calls · ${dur(m.age_seconds)}`,
        `${m.compactions} compaction${m.compactions === 1 ? "" : "s"} · peak ${tok(m.peak_context)}`))
      .child(this.row(t, "Model", m.model || "—", typeof m.rate_limit_pct === "number" ? `rate limit ${Math.round(m.rate_limit_pct)}% used` : null))
      .when(m.hints && m.hints.length > 0, (el) => el.child(
        v_flex().gap(4).p(8).rounded(6).bg(t.raised).border_l(2).border_color(t.ansi3)
          .children(m.hints.map((h, i) => div().id(`hint-${i}`).text_size(12).text_color(i === 0 ? t.foreground : t.muted).child("↳ " + h)))))
      .when(m.how === "newest-in-folder", (el) => el.child(div().text_size(10.5).text_color(t.dim)
        .child("Guessed from the newest transcript in this folder; exact once the status line runs.")));
  }

  otherRow(t, a, m, i) {
    const dot = !m || m.error || m.warm == null ? t.dim : m.warm ? t.ansi2 : t.ansi1;
    const right = !m || m.error ? "—" : `${Math.round((m.context_pct || 0) * 100)}% · ${m.warm ? dur(m.warm_seconds_left) + " warm" : "cold " + dur(m.idle_seconds)}`;
    return h_flex().id(`other-${i}`).gap(8).items_center().px(6).py(4).rounded(4)
      .hover((s) => s.bg(t.hover))
      .on_click((_e, cx) => { this.selected = a.address; if (!DEMO) run("agent.focus", { terminal: a.address }); cx.notify(); })
      .child(div().size(7).rounded(4).bg(dot).flex_shrink_0())
      .child(div().flex_1().truncate().text_color(t.foreground).child(`${a.space_name} · ${a.tab_name}`))
      .child(div().flex_shrink_0().text_size(11).text_color(m && !m.error && m.context_pct >= HIGH_PCT ? t.ansi1 : t.muted).child(right));
  }

  render() {
    const t = theme();
    const list = this.supportedAgents();
    const a = this.current(list);
    const others = list.filter((x) => x.address !== a?.address);
    return v_flex().id("root").size_full().bg(t.surface).p(12).gap(12).text_size(12.5)
      .on_size_change((size, cx) => { if (Math.abs(size.width - this.width) > 4) { this.width = size.width; cx.notify(); } })
      .overflow_y_scrollbar()
      .child(h_flex().justify_between().items_center()
        .child(div().font_semibold().text_color(t.foreground).child("Session health"))
        .child(div().text_size(11).text_color(t.dim).truncate().child(a ? `${a.space_name} · ${a.tab_name}` : "")))
      .when(!a, (el) => el.child(div().text_color(t.muted).child("No supported agents running in herdr.")))
      .when(Boolean(a), (el) => el.child(this.detail(t, a, this.data[a.address])))
      .when(others.length > 0, (el) => el.child(v_flex().gap(2)
        .child(div().pt(4).text_size(11).text_color(t.dim).child("Other sessions"))
        .children(others.map((x, i) => this.otherRow(t, x, this.data[x.address], i)))))
      .when(Boolean(this.error), (el) => el.child(div().text_size(11).text_color(t.ansi1).child("session-health: " + this.error)));
  }
}

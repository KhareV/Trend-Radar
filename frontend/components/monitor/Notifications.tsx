"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { call, parseConsent } from "@/lib/monitor/api";
import { Badge, Live, Section, Status, accessText, btn, failureText, field, useLocal, useRemote, type Access } from "./ui";

const HINT = { EMAIL: "name@example.invalid", PUSH: "mock-device-0001", WEBHOOK: "https://hooks.example.invalid/path" } as const;

/** Optional delivery. OFF by default; consent is per channel; this build can only talk to mock adapters and accepts synthetic recipients only. */
export default function Notifications({ keyValue, online, access, refreshToken }: { keyValue: string; online: boolean; access: Access; refreshToken: number }) {
  const { store, readOnly } = useLocal();
  const [remote, run, clear] = useRemote<ReturnType<typeof parseConsent>>();
  const [dest, setDest] = useState<Record<string, string>>({}), [agree, setAgree] = useState<Record<string, boolean>>({}), [token, setToken] = useState<Record<string, string>>({}), [problem, setProblem] = useState(""), [erase, setErase] = useState(false), [done, setDone] = useState("");
  const deleteRef = useRef<HTMLButtonElement>(null), confirmRef = useRef<HTMLButtonElement>(null);
  const canManage = online && (access === "READY" || access === "NEEDS_CONSENT");          // withdrawing and erasing never require consent to be on
  useEffect(() => { if (erase) confirmRef.current?.focus(); }, [erase]);
  const load = useCallback(() => run(() => call("/consent", parseConsent, { key: keyValue }), keyValue), [run, keyValue]);
  useEffect(() => { if (online && access === "READY") void load(); else { clear(); setProblem(""); setToken({}); } }, [online, access, load, refreshToken, clear]);
  async function change(channel: "EMAIL" | "PUSH" | "WEBHOOK", state: "GRANTED" | "WITHDRAWN") {
    setProblem("");
    try {
      const response = await call(`/consent`, v => v as { unsubscribe_token?: string | null }, { key: keyValue, method: "PUT", body: { channel, state, destination: state === "GRANTED" ? dest[channel] : undefined } });
      if (state === "GRANTED") setToken(t => ({ ...t, [channel]: response.unsubscribe_token ?? "" })); else setToken(t => ({ ...t, [channel]: "" }));
      await load();
      setDone(prev => (state === "GRANTED" ? `Consent for ${channel.toLowerCase()} recorded.` : `Consent for ${channel.toLowerCase()} withdrawn; nothing more will be sent on it.`) + (prev.endsWith("\u200b") ? "" : "\u200b"));
      setTimeout(() => document.getElementById(`notif-${channel}`)?.focus(), 0);                       // the control that was used has been replaced: focus its channel heading
    } catch (error) { setProblem(failureText(error)); }
  }
  async function withdrawAll() {
    setProblem("");
    const failed: string[] = [];
    for (const channel of ["EMAIL", "PUSH", "WEBHOOK"]) {
      try { await call(`/consent`, v => v, { key: keyValue, method: "PUT", body: { channel, state: "WITHDRAWN" } }); } catch { failed.push(channel.toLowerCase()); }
    }
    setDone(prev => (failed.length === 0 ? "Every notification consent was withdrawn on the server." : `Withdrawn, except ${failed.join(", ")}: those could not be reached. Try again.`) + (prev.endsWith("\u200b") ? "" : "\u200b"));
    setTimeout(() => document.getElementById("notifications-h")?.focus(), 0);
  }
  async function eraseAll() {
    setProblem("");
    try { await call("/workspace", v => v, { key: keyValue, method: "DELETE" }); store.eraseLocal(); setDone(prev => "All monitoring data held by the server for this browser, and this browser’s own monitoring data and backups, were erased." + (prev.endsWith("\u200b") ? "" : "\u200b")); setErase(false); setTimeout(() => document.getElementById("notifications-h")?.focus(), 0); }
    catch (error) { setProblem(failureText(error)); }
  }
  const data = remote.data;
  return <Section id="notifications" title="Notifications" hint="Everything stays in this app unless you opt in. Showing you evidence is not permission to send it elsewhere, so what leaves is minimal text only.">
    {!online ? <Status>Offline: notification settings cannot be changed.</Status> : access !== "READY" ? <Status>{accessText(access)} No notification can be configured and nothing is sent.</Status>
      : remote.phase === "loading" ? <Status>Loading settings…</Status> : remote.phase === "error" ? <Status alert>{remote.error}</Status> : data && <>
        <Status>{data.delivery_enabled ? "Delivery is enabled on this server, in MOCK mode: messages are recorded, never sent to a real provider." : "External delivery is OFF on this server. Nothing is sent, whatever you choose below."}</Status>
        <ul className="grid gap-3 lg:grid-cols-3">{data.channels.map(c => <li key={c.channel} className="min-w-0 space-y-2 rounded border border-border p-3 text-sm">
          <h3 id={`notif-${c.channel}`} tabIndex={-1} className="font-semibold">{c.channel === "EMAIL" ? "Email" : c.channel === "PUSH" ? "Push" : "Webhook"} <Badge>{c.state === "NOT_GRANTED" ? "no consent" : c.state.toLowerCase()}</Badge></h3>
          {c.state === "GRANTED" ? <><p className="break-all">To {c.destination_masked}. {c.effective ? "Effective." : "Consent is recorded but delivery is off, so nothing is sent."}</p>
            {token[c.channel] && <p className="break-all">Unsubscribe token (shown once): <code>{token[c.channel]}</code></p>}
            <button type="button" className={btn} onClick={() => void change(c.channel, "WITHDRAWN")}>Withdraw consent</button></> :
            <form onSubmit={e => { e.preventDefault(); void change(c.channel, "GRANTED"); }} className="space-y-2">
              <label className="flex flex-col gap-1">Synthetic recipient only<input className={field} value={dest[c.channel] ?? ""} placeholder={HINT[c.channel]} onChange={e => setDest(d => ({ ...d, [c.channel]: e.target.value }))} required /></label>
              <label className="flex min-h-11 items-start gap-2"><input type="checkbox" className="mt-1" checked={agree[c.channel] ?? false} onChange={e => setAgree(a => ({ ...a, [c.channel]: e.target.checked }))} />I consent to alerts on this channel. I can withdraw at any time; each message carries an unsubscribe route.</label>
              <button type="submit" className={btn} disabled={!(agree[c.channel] ?? false) || readOnly}>Grant consent</button></form>}
        </li>)}</ul>
        <p className="text-xs text-muted">Real email addresses, phone numbers and webhook hosts are refused in this phase: no real provider is approved.</p></>}
    {problem && <Status alert>{problem}</Status>}
    <Live>{done}</Live>
    <div className="space-y-2 rounded border border-border p-3 text-sm"><h3 className="font-semibold">Delete my monitoring data</h3><p className="text-muted">Erases the rules, alerts, audit trail and consent the server holds for this browser, then this browser’s own lists, theses, rules and backups.</p>
      {!erase ? <button type="button" ref={deleteRef} className={btn} disabled={!canManage} onClick={() => setErase(true)}>Delete…</button> : <div className="flex flex-wrap gap-2"><button type="button" ref={confirmRef} className={`${btn} border-warn text-warn`} onClick={() => void eraseAll()}>Confirm: erase everything</button><button type="button" className={btn} onClick={() => { setErase(false); setTimeout(() => deleteRef.current?.focus(), 0); }}>Keep it</button></div>}
      {!canManage && <div className="space-y-2"><p className="text-muted">{!online ? "You are offline, so the server cannot be reached to erase what it holds." : access === "CHECKING" ? "The monitoring service is still being checked." : "The monitoring service is not available here, so there is nothing on a server to erase."} You can still erase this browser’s own monitoring data and backups:</p>
        <button type="button" className={btn} onClick={() => { if (!window.confirm("Erase this browser’s lists, theses, rules and backups? This cannot be undone. Anything a server holds is not touched.")) return; store.eraseLocal(); setDone(prev => "This browser’s monitoring data and backups were erased. Anything the server holds was not touched." + (prev.endsWith("\u200b") ? "" : "\u200b")); setTimeout(() => document.getElementById("notifications-h")?.focus(), 0); }}>Erase this browser’s data only</button></div>}
      {access === "NEEDS_CONSENT" && <div className="space-y-2"><p className="text-muted">Server features are off, but the server may still hold consents recorded earlier. You can remove them without turning anything on:</p><button type="button" className={btn} disabled={!canManage} onClick={() => void withdrawAll()}>Withdraw every notification consent</button></div>}</div>
  </Section>;
}

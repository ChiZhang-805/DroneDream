import { useEffect, useRef, useState } from "react";
import { ArrowUp, X, RotateCcw, ArrowUpRight, Square } from "lucide-react";
import { askCoCo, type Consultation } from "./cocoClient";
import "./coco.css";

type Props = { open: boolean; locale: string; onOpen: () => void; onAccount: () => void; onRecovery: () => void; onClose: () => void; initialPrivacy: boolean };
type Turn = { question: string; reply: Consultation };

export function CocoMascot() {
  return <svg className="coco-pet" viewBox="0 0 64 52" aria-hidden="true" shapeRendering="crispEdges">
    <g className="coco-pet-body">
      <path fill="#302445" d="M21 8h22v4h5v4h7v4h5v16h-5v4H43v5H21v-5H9v-4H4V20h5v-4h7v-4h5z" />
      <path fill="#f5dce9" d="M23 10h18v5h6v22H17V15h6z" />
      <path fill="#fff7ed" d="M23 10h18v4H23zM18 15h26v4H18z" />
      <path fill="#cb91ce" d="M18 35h27v4H18zM26 40h13v4H26z" />
      <path fill="#251e3c" d="M21 20h22v13H21z" />
      <g className="coco-pet-eyes" fill="#ffd375"><path d="M24 25h5v3h-5zM35 25h5v3h-5z" /></g>
      <path fill="#ec6aa7" d="M31 13h6v3h-6zM7 22h10v13H7zM47 22h10v13H47z" />
      <path fill="#9969ef" d="M7 30h10v5H7zM47 30h10v5H47z" />
      <g className="coco-pet-rotors" fill="#fff0db"><path d="M5 23h14v3H5zM45 23h14v3H45z" /></g>
      <path fill="#f5dce9" d="M22 3h4v9h-4zM39 3h4v9h-4z" />
      <path fill="#ffba81" d="M22 3h4v4h-4zM39 3h4v4h-4z" />
    </g>
    <path className="coco-pet-shadow" fill="#1f153422" d="M22 48h21v2H22z" />
  </svg>;
}

// Only bold emphasis is accepted; model output cannot inject HTML or links.
function Answer({ text }: { text: string }) {
  return <p>{text.split(/(\*\*[^*]+\*\*)/g).map((part, index) => part.startsWith("**") && part.endsWith("**")
    ? <strong key={index}>{part.slice(2, -2)}</strong> : part)}</p>;
}

export function CocoEntry({ open, locale, onOpen, onAccount, onRecovery, onClose, initialPrivacy }: Props) {
  const zh = locale.startsWith("zh");
  const [privacy, setPrivacy] = useState(initialPrivacy);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState<string | null>(null);
  const [error, setError] = useState("");
  const input = useRef<HTMLTextAreaElement>(null);
  const launcher = useRef<HTMLButtonElement>(null);
  const scroll = useRef<HTMLDivElement>(null);
  const request = useRef<AbortController | null>(null);
  const busy = useRef(false);
  const panel = useRef<HTMLElement>(null);
  useEffect(() => setPrivacy(initialPrivacy), [initialPrivacy]);
  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => {
    if (open) panel.current?.querySelector<HTMLButtonElement>("button")?.focus();
  }, [open]);
  useEffect(() => { if (scroll.current) scroll.current.scrollTop = scroll.current.scrollHeight; }, [turns, pending, error, open]);
  useEffect(() => {
    if (!open || !window.visualViewport) return;
    const viewport = window.visualViewport;
    const adjust = () => panel.current?.style.setProperty("--coco-keyboard", `${Math.max(0, window.innerHeight - viewport.height - viewport.offsetTop)}px`);
    adjust(); viewport.addEventListener("resize", adjust); viewport.addEventListener("scroll", adjust);
    return () => { viewport.removeEventListener("resize", adjust); viewport.removeEventListener("scroll", adjust); };
  }, [open]);
  function close() { onClose(); launcher.current?.focus(); }
  async function send(value = draft) {
    const question = value.trim();
    if (!question || busy.current) return;
    busy.current = true;
    const controller = new AbortController(); request.current = controller;
    setPending(question); setError(""); setDraft("");
    try {
      const reply = await askCoCo(question, turns.slice(-3), locale, controller.signal);
      if (!controller.signal.aborted) setTurns(previous => [...previous, { question, reply }].slice(-20));
    } catch (reason) {
      setDraft(question);
      if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : (zh ? "暂时无法连接，请稍后重试。" : "Could not connect. Please try again."));
    } finally { busy.current = false; setPending(null); request.current = null; }
  }
  const starters = zh ? ["DroneDream 和 CoCo 有什么关系？", "我应该从哪个版本开始？", "如何找回账号？"] : ["How do CoCo and DroneDream work together?", "Which edition should I start with?", "How do I recover my account?"];
  return <aside className="coco-widget" aria-label={zh ? "CoCo 咨询" : "CoCo consultation"}>
    {open && <section ref={panel} id="coco-consultation" className="coco-panel" role="dialog" aria-labelledby="coco-title"
      onKeyDown={event => { if (event.key === "Escape") { event.stopPropagation(); close(); } }}>
      <header className="coco-header"><div className="coco-header-identity"><CocoMascot /><div><h2 id="coco-title">{privacy ? (zh ? "隐私与数据" : "Privacy & data") : "CoCo"}</h2><small>{zh ? "免费项目咨询" : "Free project help"}</small></div></div>
        <div className="coco-header-actions"><button type="button" aria-label={zh ? "清空咨询" : "Clear consultation"} disabled={!!pending || !turns.length} onClick={() => { setTurns([]); setError(""); setDraft(""); input.current?.focus(); }}><RotateCcw size={17} /></button>
        <button type="button" aria-label={zh ? "收起 CoCo" : "Close CoCo"} onClick={close}><X size={21} /></button></div>
      </header>
      {privacy ? <div className="coco-privacy">
        <p>{zh ? "网站咨询会将你的问题和最近三轮对话发送给 DroneDream 的 AI 服务。无需账号，不扣个人额度。" : "Website consultation sends your question and the last three turns to DroneDream’s AI service. No account or personal allowance is needed."}</p>
        <p>{zh ? "对话仅保留在当前页面内存中；刷新即清空。服务端只记录短期匿名用量，不保存咨询正文。请勿发送密码或私密资料。" : "This page keeps the conversation in memory until refresh. The service stores short-lived anonymous usage counts, not consultation text. Please leave out passwords and private information."}</p>
        <p>{zh ? "CoCo iPhone 的聊天和文件保存在设备上，按账号区分；发送消息时会共享相关上下文给所选模型服务。" : "CoCo on iPhone stores chats and files on-device, separated by account. Sending a message shares relevant context with the selected model service."}</p>
        <a href="/privacy/">{zh ? "完整隐私政策" : "Full privacy policy"}</a>
        <button className="coco-return" onClick={() => setPrivacy(false)}>{zh ? "返回 CoCo" : "Back to CoCo"}</button>
      </div> : <>
        <div className="coco-transcript" ref={scroll}>
          <div className="coco-welcome"><span className="coco-eyebrow">DRONEDREAM × COCO</span><h3>{zh ? "想了解些什么？" : "What would you like to know?"}</h3><p>{zh ? "产品、安装、账号——我帮你找重点。" : "Products, setup, accounts. Let’s find what you need."}</p></div>
          {!turns.length && !pending && <div className="coco-starters">{starters.map(question => <button key={question} onClick={() => void send(question)}>{question}<ArrowUpRight size={16} /></button>)}</div>}
          <div role="log" aria-label={zh ? "咨询记录" : "Consultation messages"} aria-live="polite" aria-relevant="additions">
            {turns.map((turn, index) => <div className="coco-turn" key={index}><p className="coco-question">{turn.question}</p><div className="coco-answer"><span className="coco-speaker">CoCo</span><Answer text={turn.reply.answer} />
              {!!turn.reply.sources.length && <div className="coco-sources">{turn.reply.sources.map(source => <a key={source.url} href={source.url}>{source.title}<ArrowUpRight size={12} /></a>)}</div>}
            </div></div>)}
            {pending && <><p className="coco-question">{pending}</p><p className="coco-thinking" role="status">{zh ? "正在查阅项目资料" : "Checking project knowledge"}<span aria-hidden="true">…</span></p></>}
          </div>
          {!pending && !!turns.length && <div className="coco-followups" aria-label={zh ? "继续了解" : "Explore next"}>{turns.at(-1)!.reply.followUps.map(question => <button key={question} onClick={() => void send(question)}>{question}<ArrowUpRight size={14} /></button>)}</div>}
          {error && <p className="coco-error" role="alert">{error}</p>}
        </div>
        <form className="coco-composer" onSubmit={event => { event.preventDefault(); void send(); }}>
          <label className="coco-visually-hidden" htmlFor="coco-question">{zh ? "咨询 CoCo" : "Ask CoCo"}</label>
          <textarea ref={input} id="coco-question" rows={2} maxLength={1200} value={draft} placeholder={zh ? "问问 CoCo…" : "Ask CoCo…"} disabled={!!pending}
            onChange={event => setDraft(event.target.value)} onKeyDown={event => { if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); void send(); } }} />
          {pending ? <button type="button" aria-label={zh ? "停止回答" : "Stop response"} onClick={() => request.current?.abort()}><Square size={16} /></button>
            : <button type="submit" aria-label={zh ? "发送问题" : "Send question"} disabled={!draft.trim()}><ArrowUp size={21} /></button>}
        </form>
        <p className="coco-disclosure">{zh ? "AI 回答，请以所附资料为准。" : "AI answers. Check the linked sources."}</p>
      </>}
      <footer className="coco-footer"><button onClick={onAccount}>{zh ? "账号" : "Your account"}</button><button onClick={onRecovery}>{zh ? "登录帮助" : "Sign-in help"}</button><button onClick={() => setPrivacy(!privacy)}>{zh ? "隐私" : "Privacy & data"}</button></footer>
    </section>}
    <button ref={launcher} className={`coco-launcher${open ? " is-open" : ""}`} aria-label={zh ? (open ? "收起 CoCo" : "咨询 CoCo") : (open ? "Collapse CoCo" : "Ask CoCo")} aria-expanded={open} aria-controls="coco-consultation" onClick={open ? close : onOpen}>
      <CocoMascot /><span className="coco-tooltip">{zh ? "问问 CoCo" : "Ask CoCo"}</span>
    </button>
  </aside>;
}

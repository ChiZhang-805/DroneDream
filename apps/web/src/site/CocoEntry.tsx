import { useEffect, useRef, useState } from "react";
import robot from "./assets/coco.png";
import "./coco.css";

type Props = { onAccount: () => void; onRecovery: () => void; onClose: () => void; initialPrivacy: boolean };

export function CocoEntry({ onAccount, onRecovery, onClose, initialPrivacy }: Props) {
  const [privacy, setPrivacy] = useState(initialPrivacy);
  const panel = useRef<HTMLElement>(null);
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    panel.current?.querySelector<HTMLButtonElement>("button")?.focus();
    return () => { document.body.style.overflow = overflow; previous?.focus(); };
  }, []);
  return <div className="coco-backdrop" onMouseDown={event => { if (event.target === event.currentTarget) onClose(); }}>
    <section ref={panel} className="coco-panel" role="dialog" aria-modal="true" aria-labelledby="coco-title"
      onKeyDown={event => {
        if (event.key === "Escape") { event.stopPropagation(); onClose(); }
        if (event.key !== "Tab") return;
        const items = panel.current?.querySelectorAll<HTMLElement>("button, a[href]");
        if (!items?.length) return;
        const first = items[0], last = items[items.length - 1];
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
        if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
      }}>
      <button type="button" className="coco-close" aria-label="Close CoCo" onClick={onClose}>×</button>
      <img className="coco-mark" src={robot} alt="" />
      <h2 id="coco-title">{privacy ? "Privacy & data" : "CoCo"}</h2>
      {privacy ? <>
        <p>Chats and files stay on your iPhone, separated by account. They do not sync between devices.</p>
        <p>Sending a message shares its text, recent context and enabled project notes with your selected model service. Keys use iPhone Keychain.</p>
        <p>Signing out keeps your chats and pauses reminders.</p>
        <a href="/privacy/">Full privacy policy</a>
        <button type="button" className="coco-secondary" onClick={() => setPrivacy(false)}>Back to CoCo</button>
      </> : <>
        <p>Your DroneDream companion for iPhone.</p>
        <button type="button" className="coco-primary" onClick={onAccount}>Your account</button>
        <button type="button" className="coco-secondary" onClick={onRecovery}>Sign-in help</button>
        <button type="button" className="coco-text" onClick={() => setPrivacy(true)}>Privacy & data</button>
        <small>Private TestFlight testing</small>
      </>}
    </section>
  </div>;
}

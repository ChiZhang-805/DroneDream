import { ArrowUpRight, BookOpen, CircleUserRound, MessageCircle, ShieldCheck } from "lucide-react";
import robot from "./assets/coco.png";
import "./coco.css";

type Props = { onAccount: () => void; onRecovery: () => void };

export function CocoPage({ onAccount, onRecovery }: Props) {
  return (
    <article className="coco-page">
      <header className="coco-hero">
        <div>
          <p className="coco-eyebrow">CoCo · A DroneDream sister product</p>
          <h1>A little companion.<br />Room for big ideas.</h1>
          <p className="coco-lead">Chat, collect ideas, and keep track of what comes next. CoCo brings your DroneDream account to iPhone.</p>
          <nav className="coco-actions" aria-label="CoCo shortcuts">
            <button type="button" onClick={onAccount}>Your account <ArrowUpRight aria-hidden="true" /></button>
            <a href="#help">Explore CoCo <span aria-hidden="true">↓</span></a>
          </nav>
          <p className="coco-availability">iPhone · Private TestFlight testing</p>
        </div>
        <img src={robot} alt="CoCo, a smiling flying robot with purple and orange accents" width="660" height="440" />
      </header>
      <section className="coco-family" aria-label="Product family">
        <p><strong>CoCo</strong><span>Conversations, ideas, and personal follow-ups.</span></p>
        <span className="coco-family-bridge" aria-hidden="true">↔</span>
        <p><strong>DroneDream</strong><span>The desktop workspace for planning and autonomous flight.</span></p>
        <a href="/product/">Meet DroneDream <ArrowUpRight aria-hidden="true" /></a>
      </section>
      <section id="help" className="coco-section">
        <p className="coco-eyebrow">Start here</p>
        <h2>Small tools. A calmer day.</h2>
        <div className="coco-features">
          <div><MessageCircle aria-hidden="true" /><h3>Keep a thought going</h3><p>Search past conversations, quote a message, or branch into a new idea.</p></div>
          <div><BookOpen aria-hidden="true" /><h3>Give it a place</h3><p>Save references in projects. Read a reply comfortably or listen aloud.</p></div>
          <div><ShieldCheck aria-hidden="true" /><h3>Know what happened</h3><p>Follow-ups and reminders are yours to manage. Physical robot tasks require a connected execution service; the iPhone app does not simulate completion.</p></div>
        </div>
      </section>
      <section id="account" className="coco-section coco-account">
        <CircleUserRound aria-hidden="true" />
        <div><p className="coco-eyebrow">One account, two companions</p><h2>Your DroneDream account works here.</h2><p>Use the same email in CoCo. New accounts must confirm their email before signing in.</p>
          <div className="coco-actions"><button type="button" onClick={onAccount}>Manage account</button><button className="coco-secondary" type="button" onClick={onRecovery}>Sign-in help & recovery</button></div>
        </div>
      </section>
      <section className="coco-section coco-faq" aria-label="Help with CoCo">
        <h2>A few useful answers.</h2>
        <details><summary>I normally sign in with Google or GitHub.</summary><p>Use your linked email with CoCo’s email-code sign-in. You can also use account recovery here to set a password, then return to CoCo.</p><button type="button" onClick={onRecovery}>Recover account</button></details>
        <details><summary>The email contains a link instead of a code.</summary><p>Follow the email link to confirm your account. If you still need a password, open account recovery on this website, then return to the CoCo sign-in screen. Website sign-in does not automatically sign in the iPhone app.</p><button type="button" onClick={onRecovery}>Open account recovery</button></details>
        <details><summary>How do I install CoCo?</summary><p>CoCo is currently in private TestFlight testing. Access is limited to invited testers; there is no public download link yet.</p></details>
        <details><summary>A model is unavailable or a message fails.</summary><p>Open Profile → DroneDream account in CoCo and refresh the models. Check your account allowance here. Unsent drafts remain on your iPhone.</p><button type="button" onClick={onAccount}>Open account</button></details>
      </section>
      <section id="privacy" className="coco-section coco-privacy">
        <p className="coco-eyebrow">Privacy & data</p><h2>Understand what you share.</h2>
        <ul><li>Chats, attachments and follow-ups are stored on your iPhone and separated by account. They do not sync between devices.</li><li>Sending to DroneDream shares the request, recent chat context and enabled project notes with its model service. Extracted attachment text is shared when you include it in your message.</li><li>Personal AI connections send your request to the provider you configure. Sign-in tokens and personal API keys use the iPhone Keychain.</li><li>Signing out keeps your local chats and pauses their reminders. Deleting a chat removes its local conversation and unshared attachments.</li></ul>
        <nav aria-label="CoCo resources"><a href="/privacy/">Full privacy policy</a><a href="/terms/">Terms of service</a><a href="/community/">Community & support</a><a href="https://github.com/ChiZhang-805/CoCo">Open-source code & licenses <ArrowUpRight aria-hidden="true" /></a></nav>
      </section>
    </article>
  );
}

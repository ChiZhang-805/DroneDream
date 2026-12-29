import { useEffect, useRef, useState, type AnchorHTMLAttributes } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import policies from "../../../../SECURITY.md?raw";

const sections = policies.replace(/\r\n/g, "\n").split(/(?=^# )/mu);

function section(title: string) {
  const matches = sections.filter((text) => text.startsWith("# " + title + "\n"));
  if (matches.length !== 1) throw new Error("Expected one section in SECURITY.md for " + title);
  return matches[0].trim();
}

const legalDocuments = {
  privacy: {
    label: "Privacy",
    source: section("DroneDream Privacy Policy"),
    sourcePath: "SECURITY.md#dronedream-privacy-policy",
  },
  terms: {
    label: "Terms",
    source: section("DroneDream Terms of Service"),
    sourcePath: "SECURITY.md#dronedream-terms-of-service",
  },
  "code-signing": {
    label: "Code signing",
    source: section("Code signing policy"),
    sourcePath: "SECURITY.md#code-signing-policy",
  },
};

export type LegalDocument = keyof typeof legalDocuments;

export function LegalLinks({ current }: { current?: LegalDocument }) {
  return (
    <nav className={current ? "site-legal-document-links" : "site-footer-policy-links"} aria-label="Legal documents">
      <a aria-current={current === "privacy" ? "page" : undefined} href="/privacy/">Privacy Policy</a>
      <a aria-current={current === "terms" ? "page" : undefined} href="/terms/">Terms of Service</a>
      <a aria-current={current === "code-signing" ? "page" : undefined} href="/code-signing/">Code signing policy</a>
    </nav>
  );
}

function LegalLink(props: AnchorHTMLAttributes<HTMLAnchorElement>) {
  const href = props.href?.startsWith("#")
    ? "https://github.com/ChiZhang-805/DroneDream/blob/main/SECURITY.md" + props.href
    : props.href;
  const external = Boolean(href && /^https?:/iu.test(href));
  return (
    <a
      {...props}
      href={href}
      target={external ? "_blank" : undefined}
      rel={external ? "noreferrer" : undefined}
    />
  );
}

export function LegalPage({ document }: { document: LegalDocument }) {
  const selected = legalDocuments[document];
  return (
    <div className="site-legal-page">
      <article className="site-legal-document">
        <p className="site-eyebrow">{selected.label.toUpperCase()}</p>
        <ReactMarkdown remarkPlugins={[remarkGfm]} components={{ a: LegalLink }}>
          {selected.source}
        </ReactMarkdown>
        <LegalLinks current={document} />
      </article>
    </div>
  );
}

interface PolicyDialogProps {
  onClose: () => void;
}

const policySections = (Object.keys(legalDocuments) as LegalDocument[]).map((id) => ({
  id,
  ...legalDocuments[id],
}));

function policyBody(source: string): string {
  return source.replace(/^#\s+[^\r\n]+\r?\n+/u, "");
}

export function PolicyDialog({ onClose }: PolicyDialogProps) {
  const [activeSection, setActiveSection] = useState<LegalDocument>("privacy");
  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const selectedPolicy = policySections.find((section) => section.id === activeSection)
    ?? policySections[0];

  useEffect(() => {
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    closeButtonRef.current?.focus();
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [onClose]);

  return (
    <div
      className="site-policy-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <section
        className="site-policy-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="site-policy-title"
      >
        <header className="site-policy-header">
          <div>
            <span>DroneDream</span>
            <h2 id="site-policy-title">Policies</h2>
          </div>
          <button ref={closeButtonRef} type="button" aria-label="Close policies" onClick={onClose}>
            <span aria-hidden="true">×</span>
          </button>
        </header>

        <div className="site-policy-tabs" role="tablist" aria-label="Policy sections">
          {policySections.map((section) => (
            <button
              key={section.id}
              id={`site-policy-tab-${section.id}`}
              type="button"
              role="tab"
              aria-selected={section.id === activeSection}
              aria-controls="site-policy-panel"
              onClick={() => setActiveSection(section.id)}
            >
              {section.label}
            </button>
          ))}
        </div>

        <article
          id="site-policy-panel"
          className="site-policy-content"
          role="tabpanel"
          aria-labelledby={`site-policy-tab-${selectedPolicy.id}`}
          data-source-path={selectedPolicy.sourcePath}
          tabIndex={0}
        >
          <ReactMarkdown remarkPlugins={[remarkGfm]} components={{ a: LegalLink }}>
            {policyBody(selectedPolicy.source)}
          </ReactMarkdown>
        </article>
      </section>
    </div>
  );
}

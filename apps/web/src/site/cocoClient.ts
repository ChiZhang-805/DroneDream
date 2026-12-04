export type Consultation = { answer: string; sources: { title: string; url: string }[]; followUps: string[] };
export async function askCoCo(question: string, turns: { question: string; reply: Consultation }[], locale: string, signal: AbortSignal): Promise<Consultation> {
  const zh = locale.startsWith("zh");
  const base = (import.meta.env.VITE_SUPABASE_URL as string | undefined)?.replace(/\/+$/, "");
  if (!base) throw new Error(zh ? "咨询服务暂不可用。" : "Consultation is temporarily unavailable.");
  const response = await fetch(`${base}/functions/v1/coco-consult`, {
    method: "POST", headers: { "Content-Type": "application/json", apikey: import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY || "" },
    body: JSON.stringify({ question, locale, history: turns.map(turn => ({ question: turn.question, answer: turn.reply.answer })) }),
    signal: AbortSignal.any([signal, AbortSignal.timeout(45_000)]), credentials: "omit",
  });
  if (!response.ok) throw new Error(response.status === 429
    ? (zh ? "免费咨询暂时达到使用上限，请稍后再来。" : "Free consultation is at its limit. Please try again later.")
    : (zh ? "暂时无法连接咨询服务，你的问题已保留。" : "Could not reach CoCo. Your question has been kept."));
  const data = await response.json();
  if (typeof data.answer !== "string" || !data.answer.trim() || data.answer.length > 2500 || !Array.isArray(data.sources) || !Array.isArray(data.followUps)) throw new Error(zh ? "回答未能完成，请重试。" : "The answer could not be completed. Please try again.");
  return { answer: data.answer, sources: data.sources.filter((s: { url?: unknown; title?: unknown }) => typeof s.url === "string" && /^https:\/\/getdronedream\.com\/(manual|product|pricing|cli|coco|privacy|terms|community)\//.test(s.url) && typeof s.title === "string").slice(0, 2), followUps: data.followUps.filter((s: unknown) => typeof s === "string" && s.length > 0 && s.length < 100).slice(0, 3) };
}

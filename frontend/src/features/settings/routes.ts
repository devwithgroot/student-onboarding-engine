import type { Channel } from "../../types/api";

const CHANNELS: Channel[] = ["whatsapp", "sms", "email"];

/** "whatsapp > sms, email" -> [["whatsapp","sms"],["email"]]: routes in parallel, fallbacks with ">". */
export function parseRoutes(text: string): { routes: Channel[][]; error: string | null } {
  const routes = text
    .split(",")
    .map((r) => r.split(">").map((c) => c.trim().toLowerCase()).filter(Boolean))
    .filter((r) => r.length);
  if (!routes.length) return { routes: [], error: "At least one channel is required" };
  const bad = routes.flat().filter((c) => !CHANNELS.includes(c as Channel));
  if (bad.length) return { routes: [], error: `Unknown channel: ${bad.join(", ")}` };
  const flat = routes.flat();
  if (new Set(flat).size !== flat.length) return { routes: [], error: "A channel can only appear once" };
  return { routes: routes as Channel[][], error: null };
}

export function formatRoutes(routes: Channel[][]): string {
  return routes.map((r) => r.join(" > ")).join(", ");
}

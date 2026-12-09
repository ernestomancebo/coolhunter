/** Errors leave as problem+json, the same shape the shopper API uses. */
export function problem(
  status: number,
  title: string,
  headers: Record<string, string> = {},
): Response {
  return new Response(JSON.stringify({ type: "about:blank", title, status }), {
    status,
    headers: { "content-type": "application/problem+json", ...headers },
  });
}

export const unauthorized = () =>
  problem(401, "Unauthorized", { "www-authenticate": "Bearer" });

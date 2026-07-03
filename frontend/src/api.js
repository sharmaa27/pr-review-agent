// Thin fetch wrapper. Base is empty in dev (Vite proxies /api) and in prod
// (nginx serves the SPA and proxies /api to the backend).
async function get(path) {
  const r = await fetch(path);
  if (!r.ok) throw new Error(`${path} -> ${r.status}`);
  return r.json();
}

export const api = {
  stats: () => get("/api/stats"),
  reviews: () => get("/api/reviews"),
  comments: (id) => get(`/api/reviews/${id}/comments`),
};

// Where the page finds the CLIP backend. Empty = the same host that served this page
// (the backend serves the page itself at /app). For a separately hosted frontend set the
// backend's address, e.g. 'https://clip-api.example.com', and on the backend set
// RYA_CORS_ORIGINS and FRONTEND_URL to this site's address.
window.CLIP_CONFIG = { apiBase: '' };

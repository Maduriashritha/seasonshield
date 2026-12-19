# Connecting SeasonShield to FastAPI

The app runs in demo mode without configuration. Demo weather, crop stages and planning scenarios are illustrative and explicitly labeled. The in-app inbox does not synthesize weather or risk alerts.

Set `VITE_API_BASE_URL=http://127.0.0.1:8000` in `.env.local` for local development. A hosted preview needs a browser-reachable HTTPS FastAPI URL. Configure FastAPI CORS for the frontend origin. This variable is public; do not store credentials in it.

`src/api.ts` centralizes the listed GET endpoint paths, query serialization, timeouts and HTTP error messages. `/health` checks reachability. With a reachable backend, the analysis form and the response inspectors can request real data; they show the raw response rather than assuming field shapes. Analysis query names are preliminary and should be checked against the service’s OpenAPI contract before deployment.

`src/feeds.ts` handles the existing `/alerts`, `/villages`, and `/weather/forecast` response adapters. The alert reader recognizes an array or a list under `alerts`, `items`, or `data`. Records need a title, description and recognized severity; action and timestamp remain unavailable when omitted. The inbox checks the selected district and crop and rechecks periodically while the tab is open. Villages can also be entered manually without implying village-level weather coverage. A forecast issue is recorded only when a recognized issue timestamp is returned; no risk change is inferred from an issue timestamp. Confirm query parameters and shapes against the deployed OpenAPI schema.

To complete live integration, map verified schemas for weather series, crop stages, recommendations, risk and SHAP into the corresponding views. A successful health check is not proof of dataset, model, or Gemini availability. Plans, read state, and preferences are per tab; no backend writes are made. Financial and water worksheets calculate only from user-entered assumptions and are not supply, demand, or outcome forecasts.

Browser push is intentionally disabled. A future integration needs secure hosting, a service worker, a real authorized push subscription and delivery service, and explicit user permission requested from an in-context user action. In-app preferences alone must not prompt for permission or register a push subscription.

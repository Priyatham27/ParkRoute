# Local API
Explore [Swagger](http://127.0.0.1:8000/docs). GET /health checks the process. The paths below use /api. Bodies are JSON. Invalid domain input returns 422. No authentication is configured.

| Method | Path | Input or result |
|---|---|---|
| GET | /scenarios | Ordered preset names indexed from zero |
| POST | /scenarios/load | {"scenario":7} loads the conflict |
| POST | /scenarios/reset, /simulation/reset | Regenerate current settings |
| GET | /carriers, /vehicles, /deliveries, /parking | Fleet or point records |
| POST | /deliveries | {"id":"D99","vehicle":"V01","node":153} |
| PATCH, DELETE | /deliveries/{id} | Partial fields or removal before playback |
| POST | /deliveries/import | {"csv":"..."} replaces demand |
| POST, PATCH | /parking, /parking/{id} | New id and node, or edits such as {"capacity":2} |
| POST | /optimize, /compare, /reoptimize | Empty object recomputes all methods. Supplying config restarts dispatch. generate=true rebuilds demand |
| GET | /reservations | M4 visits |
| POST | /reservations | {"delivery_id":"D01","bay":"P01","start":120} constrains bay and minimum start for shared methods |
| PATCH | /reservations/{delivery_id} | Change bay or start, or {"cancel":true} to remove the constraint |
| GET | /analytics, /simulation/state | Snapshot including runs, coordinates, events and prior plans |
| POST | /simulation/start, /simulation/pause, /simulation/step | Empty object. Step advances speed seconds |
| POST | /simulation/speed | {"speed":30} |
| POST | /simulation/event | {"kind":"delay","vehicle":"V01","bay":"P01","minutes":12} |
| GET | /explanations/{id} | Adaptive choices matching vehicle, delivery or bay |
| POST | /benchmarks/run | {"config":{"scenario":0,"seed":42},"repetitions":3} |
| GET | /benchmarks/{id} | Poll progress and results |
| POST | /benchmarks/{id}/cancel | Stop at a repetition boundary |

Event kinds are delay, block, restore, extend, traffic, urgent, breakdown, search and risk. Config defaults are defined in domain.py. For a preset benchmark use the config from a loaded snapshot. Each run has method, rows, positions, metrics, missing and ms. Row route and foot are indexes into coords. Times are offsets from config.hour. carrier and vehicle IDs refer to the fleet. Visit IDs are delivery lists. The snapshot id changes after a replan.

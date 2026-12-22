# Measured simulation results
Run `python -m backend.measure` from the root with the environment activated. The script writes [raw results](results.csv). Each of the first six presets uses seeds 42, 43 and 44 with up to 180 s of arrival delay and ±15% service variation. The vehicle-delay preset overrides V01 with 720 s. Closure removes P01. Each seed shares demand and dispatch shocks across all methods. A deterministic failure draw is keyed by vehicle and first customer for unreserved visits. Groups can change between methods.

## Results from 72 simulated runs
All 18 runs per method served all requested customers. Times below are seconds. Work is the sum across vehicles. SD here is the sample standard deviation of work across all 18 runs. The lab reports population SD for the selected batch. P90 is the mean of run-level wait percentiles.

| Method | Mean work | Median | SD | Mean total wait | P90 | Mean late count | Mean wait gap |
|---|---:|---:|---:|---:|---:|---:|---:|
| M1 | 11731.6 | 10514 | 3321.8 | 2087.2 | 258.7 | 11.22 | 22.0 |
| M2 | 7987.9 | 7494.5 | 2066.1 | 1306.8 | 402.7 | 5.83 | 80.1 |
| M3 | 11450.4 | 9629 | 4402.9 | 4933.3 | 1297.6 | 13.67 | 151.2 |
| M4 | 7237.6 | 6965 | 1538.3 | 614.3 | 195.2 | 5.06 | 79.6 |

M4 reduced mean work by 36.8% relative to M3 using 100 × (baseline − proposed) / baseline. The strict protection of future bookings can make M3 expensive when an overrun prevents fitting into a short gap. A different missed-slot policy could materially change this comparison. M4 had a larger average carrier gap than M1. On Unexpected Vehicle Delay, seed 43, M2 took 6234 s and M4 took 6460 s, a 3.6% regression.

Three seeds per setting give a smoke benchmark. The pooled mean gives each preset equal weight despite differing customer counts. This does not measure real-world savings. For a longer test, select one preset in Research Lab, set repetitions to 30, use the same uncertainty and variation, and export the results. Inspect failures before comparing feasible-only means. Undefined improvements display a dash.

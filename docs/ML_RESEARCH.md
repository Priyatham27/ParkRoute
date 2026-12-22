# Service Time Estimation

**Question.** When planned service information is missing, how well can we estimate planned seconds per package-bearing stop using parcel features?

## Reproduce

Activate the project environment, install backend/requirements.txt, then run these from the repository root.

```
python -m backend.sample
python -m backend.research
```

The [official registry](https://registry.opendata.aws/amazon-last-mile-challenges/) describes the Amazon Last Mile Routing Research Challenge. The importer reads new_route_data.json, new_package_data.json and new_travel_times.json under the [public model apply sample](https://amazon-last-mile-challenges.s3.amazonaws.com/almrrc2021/almrrc2021-data-training/model_apply_inputs/new_route_data.json). Credit Amazon. The data is [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). Use for permitted noncommercial research. This analysis groups parcel records, normalizes missing fields and computes derived aggregate metrics.

The default ignored directory is backend/sample_data. Set PARKROUTE_AMAZON_DIR to a dedicated directory before download and startup for another location. The downloader checks a common set of route IDs. The optional research API trains on first load and keeps the fitted model in process. Restart after replacing files. No raw data is included in Git. A deployment must provision the files separately. A missing sample leaves live dispatch usable.

## Coverage and method

The downloaded inputs contained 13 routes, 2,038 package-bearing stops and 3,129 parcels. All 2,038 stops had complete planned labels and valid dimensions. 2,919 parcels lacked a complete window. Nonstandard NaN values become null. Weights remain unknown. Inspection shows parcel dimensions, window endpoints in UTC and the sum of planned parcel seconds per stop. Travel matrices are checked for coverage and excluded from training.

Features are parcel count, sum, maximum, mean and population standard deviation of volume in cubic centimeters, and longest side in centimeters. The target never enters the feature vector. Incomplete target rows are skipped. Missing dimensions make the volume features unknown. The forest pipeline fits a median imputer within each training fold.

Leave one route out, train on the other twelve and score every held-out stop once. The count median uses the training global median for unseen counts. The regressor uses scikit-learn 1.8.0 with 60 trees and seed 42. Report pooled stop-level errors in seconds.

| Estimator | MAE | RMSE | Median absolute error |
|---|---:|---:|---:|
| Global median | 53.33 | 102.91 | 26.00 |
| Median by package count | **46.09** | **91.26** | **23.00** |
| Random forest | 56.35 | 97.66 | 32.81 |

The lowest MAE selects the count median. Package count captures part of the planned workload. The more flexible model can fit sample-specific variation. Forest importance from the full fit describes split contributions and has no causal interpretation. The same folds guided selection, so the error of the selected method still needs external validation.

The Historical Research form assumes identical dimensions for the entered parcels and flags unseen counts or features beyond observed ranges. The chosen estimator only uses count. The result is optional and does not populate live dispatch. These data provide no evidence about actual service times, parking occupancy or local operating savings.

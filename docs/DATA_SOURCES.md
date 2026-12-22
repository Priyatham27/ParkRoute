# Data sources
The default scenario uses a generated 21 × 15 grid near 17.724 N, 83.305 E with 40 m edges, synthetic one-way streets, generated customer positions, fictional carriers and assumed bay availability. Coordinates serve visualization. All operating hours span the demo horizon. No marked bay, depot or address is verified. Leaflet uses latitude then longitude. Reverse the order for GeoJSON. Optional tiles are © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright). Keep attribution and follow the [tile policy](https://operations.osmfoundation.org/policies/tiles/). There is no tile prefetch.

## Custom demand
Download frontend/public/example.csv from the optimizer. Use carrier A or B, kilograms, seconds and deadlines relative to dispatch. A point farther than 0.0005 degrees from its closest graph node is flagged inaccessible. Successful imports replace the demand list. Check unserved IDs after import.

## Amazon challenge
The [AWS registry](https://registry.opendata.aws/amazon-last-mile-challenges/) describes obfuscated historical locations and links to licensing and citation information. Review the terms before use or redistribution. No historical records are bundled. The [challenge file layout](https://github.com/r-rb/routingchallenge) informed the input filenames.

Run `python -m backend.amazon PATH_TO_INPUT_DIRECTORY --limit 2` from the repository root. The importer streams route-keyed JSON objects one route at a time, retaining selected records. It accepts route_data.json and optional package_data.json, travel_times.json and actual_sequences.json with support for new_ prefixes. It computes observed-order matrix travel sums only when all required legs are present. Missing weights remain null. Dimensions give no measured mass. Planned service is separate from parking. The synthetic example in backend/fixtures tests the schema. Historical results are a separate CLI analysis and are never automatically placed on local bays.

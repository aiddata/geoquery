import type { RequestDataset } from '../api.js';
import type { CartItem } from '../stores/cart.js';

/**
 * The cart as `POST /api/analytics/requests/` takes it. The visualize step
 * sends the same entries to `POST /api/visualize/selection/`, so the map shows
 * exactly what submitting would request.
 */
export function requestDatasets(items: CartItem[]): RequestDataset[] {
	return items.map((item) => ({
		datasetName: item.datasetName,
		datasetType: item.datasetType,
		extractTypes: item.extractTypes,
		resources: item.resources,
		resourceLabels: item.resourceLabels,
		kwargs: item.kwargs,
		// Feature datasets: this version's output column prefix
		...(item.kwargs ? { name: item.customName } : {})
	}));
}

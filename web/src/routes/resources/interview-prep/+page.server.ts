import type { PageServerLoad } from './$types';
import { getInterviewPrepResources, SITE_URL } from '$lib/server/api';
import type { ResourceSummary } from '$lib/types';

export const load: PageServerLoad = async () => {
	let guides: ResourceSummary[] = [];
	let unavailable = false;

	try {
		const res = await getInterviewPrepResources({ per_page: '100' });
		guides = res.items;
	} catch {
		unavailable = true;
	}

	const totalReadTime = guides.reduce((sum, item) => sum + (item.read_time ?? 0), 0);

	return {
		siteUrl: SITE_URL,
		meta: {
			title: 'Interview prep guide | ASoundJob',
			description:
				'A structured six-part technical study track for audio engineering interviews: signal chains, DSP, acoustics, live sound, real-time C++, and major employers.'
		},
		guides,
		totalReadTime,
		unavailable
	};
};

import type { PageServerLoad } from './$types';
import { getResources, SITE_URL } from '$lib/server/api';
import type { ResourceSummary } from '$lib/types';

export const load: PageServerLoad = async () => {
	let items: ResourceSummary[] = [];
	let unavailable = false;

	try {
		const res = await getResources({ per_page: '100' });
		items = res.items;
	} catch {
		unavailable = true;
	}

	const interviewPrep = items.filter((item) => item.category === 'interview-prep');
	const careerGuides = items.filter((item) => item.category === 'career-guide');
	const otherGuides = items.filter(
		(item) => item.category !== 'interview-prep' && item.category !== 'career-guide'
	);

	return {
		siteUrl: SITE_URL,
		meta: {
			title: 'Career resources | ASoundJob',
			description:
				'Technical interview prep, DSP and acoustics study guides, portfolio checklists, and salary bands for audio professionals.'
		},
		total: items.length,
		interviewPrep,
		careerGuides,
		otherGuides,
		unavailable
	};
};

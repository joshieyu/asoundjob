import { error } from '@sveltejs/kit';
import type { PageServerLoad } from './$types';
import { getJob, getCategories, SITE_URL } from '$lib/server/api';
import { buildJobPosting } from '$lib/jsonld';
import { renderDescription } from '$lib/sanitize';

export const load: PageServerLoad = async ({ params }) => {
	const [job, categories] = await Promise.all([
		getJob(Number(params.id)).catch(() => null),
		getCategories().catch(() => ({ categories: [] }))
	]);
	if (!job) error(404, 'Job not found');

	const rawDescription = job.description ?? '';
	const { html: description, plain: plainDescription } = renderDescription(rawDescription);

	const open = job.is_active;
	const jsonLd = open
		? buildJobPosting(job, description ?? `<p>${plainDescription}</p>`, plainDescription, SITE_URL)
		: null;

	return {
		siteUrl: SITE_URL,
		job,
		description,
		plainDescription,
		jsonLd,
		indexable: open,
		categories: categories.categories,
		meta: {
			title: `${job.title} at ${job.company?.name ?? 'Unknown company'} | ASoundJob`,
			description: plainDescription.slice(0, 158)
		}
	};
};

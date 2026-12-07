import { error } from '@sveltejs/kit';
import type { PageServerLoad } from './$types';
import { isIndexableCompany } from '$lib/jsonld';
import { getCategories, getCompany, getCompanyCategories, SITE_URL, ApiError } from '$lib/server/api';

export const load: PageServerLoad = async ({ params }) => {
	let company;
	try {
		company = await getCompany(params.slug);
	} catch (err) {
		if (err instanceof ApiError && err.status === 404) error(404, 'Company not found');
		throw err;
	}

	const [categories, jobCategories] = await Promise.all([
		getCompanyCategories().catch(() => null),
		getCategories().catch(() => null)
	]);

	return {
		siteUrl: SITE_URL,
		company,
		indexable: isIndexableCompany(company),
		categoryNames: (categories?.categories ?? []).map((c) => c.name),
		jobCategoryNames: (jobCategories?.categories ?? []).map(
			(c) => [c.id, c.name] as [string, string]
		),
		meta: {
			title: `${company.name} | ASoundJob`,
			description: (
				company.description ?? `${company.name} on ASoundJob — open roles and company details.`
			).slice(0, 158)
		}
	};
};

import type { RequestHandler } from './$types';
import { SITE_URL, api } from '$lib/server/api';
import { isIndexableCompany } from '$lib/jsonld';
import type { CategoryInfo, Job, Paginated, ResourceSummary } from '$lib/types';
import { SPECIALTY_BY_ID } from '$lib/specialties';

interface CompanySitemapItem {
	slug: string;
	board_jobs_count: number;
	description: string | null;
	last_scraped_at: string | null;
	created_at: string;
}

const PER_PAGE = 100;
const MAX_JOB_PAGES = 60;
const MAX_COMPANY_PAGES = 30;
const MAX_RESOURCE_PAGES = 10;

export const GET: RequestHandler = async () => {
	const staticRoutes = [
		'',
		'/jobs',
		'/jobs/submit',
		'/companies',
		'/companies/blocked',
		'/resources',
		'/resources/interview-prep',
		'/about'
	];

	const specialtyEntries: string[] = [];
	try {
		const { categories } = await api<{ categories: CategoryInfo[] }>('/api/categories');
		for (const category of categories) {
			const specialty = SPECIALTY_BY_ID.get(category.id);
			if (specialty && category.job_count > 0) {
				specialtyEntries.push(
					`\t<url><loc>${SITE_URL}/jobs/${specialty.slug}</loc><priority>0.7</priority></url>`
				);
			}
		}
	} catch (err) {
		console.warn('sitemap: specialty URLs omitted —', err);
	}

	const jobEntries: string[] = [];
	try {
		for (let page = 1; page <= MAX_JOB_PAGES; page++) {
			const result = await api<Paginated<Job>>(
				`/api/jobs?per_page=${PER_PAGE}&page=${page}&sort=newest`
			);
			for (const job of result.items) {
				const lastmod = (job.posted_date ?? job.scraped_at ?? '').slice(0, 10);
				jobEntries.push(
					`\t<url><loc>${SITE_URL}/jobs/${job.id}</loc>${lastmod ? `<lastmod>${lastmod}</lastmod>` : ''}<priority>0.8</priority></url>`
				);
			}
			if (page >= result.pages) break;
		}
	} catch (err) {
		console.warn('sitemap: job URLs omitted —', err);
	}

	const companyEntries: string[] = [];
	try {
		for (let page = 1; page <= MAX_COMPANY_PAGES; page++) {
			const result = await api<Paginated<CompanySitemapItem>>(
				`/api/companies?per_page=${PER_PAGE}&page=${page}&sort=board&direction=desc`
			);
			for (const company of result.items) {
				if (!isIndexableCompany(company)) continue;
				const lastmod = (company.last_scraped_at ?? '').slice(0, 10);
				companyEntries.push(
					`\t<url><loc>${SITE_URL}/companies/${company.slug}</loc>${lastmod ? `<lastmod>${lastmod}</lastmod>` : ''}<priority>0.5</priority></url>`
				);
			}
			if (page >= result.pages) break;
		}
	} catch (err) {
		console.warn('sitemap: company URLs omitted —', err);
	}

	const resourceEntries: string[] = [];
	try {
		for (let page = 1; page <= MAX_RESOURCE_PAGES; page++) {
			const result = await api<Paginated<ResourceSummary>>(
				`/api/resources?per_page=${PER_PAGE}&page=${page}`
			);
			for (const resource of result.items) {
				if (!resource.published) continue;
				resourceEntries.push(
					`\t<url><loc>${SITE_URL}/resources/${encodeURIComponent(resource.slug)}</loc><priority>0.7</priority></url>`
				);
			}
			if (page >= result.pages) break;
		}
	} catch (err) {
		console.warn('sitemap: resource URLs omitted —', err);
	}

	const urls = [
		...staticRoutes.map(
			(route) =>
				`\t<url><loc>${SITE_URL}${route || '/'}</loc><priority>${route === '' ? '1.0' : '0.6'}</priority></url>`
		),
		...specialtyEntries,
		...resourceEntries,
		...jobEntries,
		...companyEntries
	].join('\n');

	const xml = `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${urls}\n</urlset>\n`;

	return new Response(xml, {
		headers: {
			'Content-Type': 'application/xml',
			'Cache-Control': 'max-age=3600'
		}
	});
};

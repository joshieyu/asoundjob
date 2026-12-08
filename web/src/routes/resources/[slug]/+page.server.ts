import { error } from '@sveltejs/kit';
import type { PageServerLoad } from './$types';
import { ApiError, getResource, getResources, SITE_URL } from '$lib/server/api';
import { renderMarkdown } from '$lib/markdown';
import type { ResourceSummary } from '$lib/types';

function fallbackReadTime(body: string): number {
	const words = body.trim().split(/\s{1,16}/).filter(Boolean).length;
	return Math.max(1, Math.round(words / 220));
}

export const load: PageServerLoad = async ({ params }) => {
	let resource;
	try {
		resource = await getResource(params.slug);
	} catch (err) {
		if (err instanceof ApiError) {
			error(err.status === 404 ? 404 : err.status, err.message);
		}
		error(503, 'Could not load this resource right now.');
	}

	const allResources = await getResources({ per_page: '100' }).catch(() => null);
	const ordered: ResourceSummary[] = allResources?.items ?? [];
	const currentIndex = ordered.findIndex((item) => item.slug === resource.slug);
	const prev = currentIndex > 0 ? ordered[currentIndex - 1] : null;
	const next =
		currentIndex >= 0 && currentIndex < ordered.length - 1 ? ordered[currentIndex + 1] : null;

	const { html, headings } = renderMarkdown(resource.body);
	const readTime = resource.read_time ?? fallbackReadTime(resource.body);
	const description = resource.summary?.trim() || resource.title;

	const jsonLd = {
		'@context': 'https://schema.org',
		'@type': 'Article',
		headline: resource.title,
		description,
		datePublished: resource.created_at,
		dateModified: resource.updated_at,
		mainEntityOfPage: {
			'@type': 'WebPage',
			'@id': `${SITE_URL}/resources/${resource.slug}`
		},
		author: {
			'@type': 'Organization',
			name: 'Young Audio Professionals',
			url: SITE_URL
		},
		publisher: {
			'@type': 'Organization',
			name: 'ASoundJob',
			url: SITE_URL,
			logo: {
				'@type': 'ImageObject',
				url: `${SITE_URL}/favicon-180.png`
			}
		},
		url: `${SITE_URL}/resources/${resource.slug}`
	};

	return {
		siteUrl: SITE_URL,
		resource,
		html,
		headings,
		readTime,
		prev,
		next,
		jsonLd,
		meta: {
			title: `${resource.title} | ASoundJob`,
			description
		}
	};
};

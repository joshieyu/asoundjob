import { env } from '$env/dynamic/private';
import type { RequestHandler } from './$types';

const rawApiUrl = (env.API_URL ?? 'http://127.0.0.1:8000').trim();
const API_URL = rawApiUrl.endsWith('/') ? rawApiUrl.slice(0, -1) : rawApiUrl;

export const GET: RequestHandler = async ({ url }) => {
	const target = `${API_URL}/api/jobs/rss${url.search}`;
	let upstream: Response;
	try {
		upstream = await fetch(target, {
			headers: {
				Accept: 'application/rss+xml, application/xml;q=0.9, */*;q=0.8'
			}
		});
	} catch {
		return new Response('The job board backend is unreachable right now.', {
			status: 503,
			headers: { 'Content-Type': 'text/plain; charset=utf-8' }
		});
	}

	const body = await upstream.text();
	if (!upstream.ok) {
		return new Response(body || `Upstream error (${upstream.status})`, {
			status: upstream.status,
			headers: {
				'Content-Type': upstream.headers.get('content-type') ?? 'text/plain; charset=utf-8'
			}
		});
	}

	return new Response(body, {
		status: 200,
		headers: {
			'Content-Type':
				upstream.headers.get('content-type') ?? 'application/rss+xml; charset=utf-8',
			'Cache-Control': upstream.headers.get('cache-control') ?? 'public, max-age=900'
		}
	});
};

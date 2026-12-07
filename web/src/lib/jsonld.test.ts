import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
	buildJobPosting,
	isIndexableCompany,
	serializeJsonLd,
	type JobPostingInput
} from './jsonld.ts';

// Scraped job titles and company names reach the JSON-LD object unsanitized.
const breakout = 'Sound Designer </script><img src=x onerror=alert(1)>';

test('a title containing </script> cannot close the script element', () => {
	const serialized = serializeJsonLd({ title: breakout });
	assert.ok(!serialized.includes('</script>'));
	assert.ok(!serialized.includes('<'));
	assert.ok(!serialized.includes('>'));
	assert.ok(serialized.includes('\\u003c/script\\u003e'));
});

test('escaping survives round-tripping — the parsed value is unchanged', () => {
	const parsed = JSON.parse(serializeJsonLd({ title: breakout }));
	assert.equal(parsed.title, breakout);
});

test('every field is escaped, not just known ones', () => {
	const serialized = serializeJsonLd({
		title: breakout,
		hiringOrganization: { name: 'Acme </script><script>alert(2)</script>' },
		description: '<p>Mix & master</p>'
	});
	assert.ok(!/[<>&]/.test(serialized));
	const parsed = JSON.parse(serialized);
	assert.equal(parsed.hiringOrganization.name, 'Acme </script><script>alert(2)</script>');
	assert.equal(parsed.description, '<p>Mix & master</p>');
});

test('ampersands are escaped so entities cannot be smuggled in', () => {
	const serialized = serializeJsonLd({ title: 'Foley & Co' });
	assert.equal(serialized, '{"title":"Foley \\u0026 Co"}');
});

function sampleJob(overrides: Partial<JobPostingInput> = {}): JobPostingInput {
	return {
		id: 42,
		title: 'Acoustic Engineer',
		location: 'Boston, MA',
		country: 'US',
		country_name: 'United States',
		remote: false,
		job_type: 'full-time',
		salary_min: 120000,
		salary_max: 150000,
		salary_currency: 'USD',
		posted_date: '2026-11-15',
		created_at: '2026-11-15T00:00:00Z',
		expires_date: null,
		company: {
			name: 'Bose',
			website_url: 'https://www.bose.com',
			logo_url: null,
			headquarters: 'Framingham, MA'
		},
		...overrides
	};
}

test('buildJobPosting omits JSON-LD when job has no location, country, or headquarters', () => {
	const job = sampleJob({
		location: null,
		country: null,
		country_name: null,
		company: { name: 'Mystery Audio', headquarters: null }
	});
	assert.equal(
		buildJobPosting(job, '<p>Design loudspeakers.</p>', 'Design loudspeakers.', 'https://asoundjob.com'),
		null
	);
});

test('buildJobPosting falls back to company headquarters for jobLocation', () => {
	const job = sampleJob({
		location: null,
		country: null,
		country_name: null,
		company: { name: 'Bose', headquarters: 'Framingham, MA' }
	});
	const ld = buildJobPosting(
		job,
		'<p>Design loudspeakers.</p>',
		'Design loudspeakers.',
		'https://asoundjob.com'
	);
	assert.ok(ld !== null);
	assert.deepEqual(ld.jobLocation, {
		'@type': 'Place',
		address: {
			'@type': 'PostalAddress',
			addressLocality: 'Framingham, MA',
			addressCountry: undefined
		}
	});
});

test('buildJobPosting never emits TELECOMMUTE without applicantLocationRequirements', () => {
	const remoteNoCountry = sampleJob({
		remote: true,
		location: 'Remote - Europe',
		country: null,
		country_name: null
	});
	const ld = buildJobPosting(
		remoteNoCountry,
		'<p>Build audio plugins.</p>',
		'Build audio plugins.',
		'https://asoundjob.com'
	);
	assert.ok(ld !== null);
	assert.equal(ld.jobLocationType, undefined);
	assert.equal(ld.applicantLocationRequirements, undefined);
	assert.ok(ld.jobLocation !== undefined);

	const remoteWithCountry = sampleJob({
		remote: true,
		location: 'Remote',
		country: 'US',
		country_name: 'United States'
	});
	const ldUs = buildJobPosting(
		remoteWithCountry,
		'<p>Build audio plugins.</p>',
		'Build audio plugins.',
		'https://asoundjob.com'
	);
	assert.ok(ldUs !== null);
	assert.equal(ldUs.jobLocationType, 'TELECOMMUTE');
	assert.deepEqual(ldUs.applicantLocationRequirements, {
		'@type': 'Country',
		name: 'United States'
	});
});

test('buildJobPosting omits JSON-LD when description or organization is empty', () => {
	assert.equal(buildJobPosting(sampleJob(), '<p></p>', '   ', 'https://asoundjob.com'), null);
	assert.equal(
		buildJobPosting(sampleJob({ company: null }), '<p>Role</p>', 'Role', 'https://asoundjob.com'),
		null
	);
});

test('isIndexableCompany keeps companies with open board roles or descriptions', () => {
	assert.equal(isIndexableCompany({ board_jobs_count: 0, description: null }), false);
	assert.equal(isIndexableCompany({ board_jobs_count: 0, description: '   ' }), false);
	assert.equal(isIndexableCompany({ board_jobs_count: 1, description: null }), true);
	assert.equal(isIndexableCompany({ board_jobs_count: 0, description: 'Pro audio maker.' }), true);
});

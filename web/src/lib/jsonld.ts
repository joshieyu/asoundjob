export interface IndexableCompanyLike {
	board_jobs_count: number;
	description?: string | null;
}

export interface JobPostingInput {
	id: number;
	title: string;
	location: string | null;
	country: string | null;
	country_name: string | null;
	remote: boolean;
	job_type: string | null;
	salary_min: number | null;
	salary_max: number | null;
	salary_currency: string | null;
	posted_date: string | null;
	created_at: string;
	expires_date: string | null;
	company: {
		name: string;
		website_url?: string | null;
		logo_url?: string | null;
		headquarters?: string | null;
	} | null;
}

const EMPLOYMENT_TYPES: Record<string, string> = {
	'full-time': 'FULL_TIME',
	'part-time': 'PART_TIME',
	contract: 'CONTRACTOR',
	temporary: 'TEMPORARY',
	internship: 'INTERN',
	volunteer: 'VOLUNTEER'
};

export function isIndexableCompany(company: IndexableCompanyLike): boolean {
	return company.board_jobs_count > 0 || Boolean(company.description?.trim());
}

export function buildJobPosting(
	job: JobPostingInput,
	description: string,
	plainDescription: string,
	siteUrl: string
): Record<string, unknown> | null {
	const company = job.company;
	if (!company?.name?.trim() || !plainDescription.trim()) {
		return null;
	}
	const locationText = job.location?.trim() || company.headquarters?.trim() || null;
	const countryCode = job.country?.trim() || null;
	const hasJobLocation = Boolean(locationText || countryCode);
	const hasRemoteRequirement = Boolean(job.remote && countryCode);
	if (!hasJobLocation && !hasRemoteRequirement) {
		return null;
	}
	return {
		'@context': 'https://schema.org',
		'@type': 'JobPosting',
		title: job.title,
		description,
		identifier: { '@type': 'PropertyValue', name: 'ASoundJob', value: String(job.id) },
		datePosted: job.posted_date ?? job.created_at.slice(0, 10),
		validThrough: job.expires_date ?? undefined,
		employmentType: (job.job_type && EMPLOYMENT_TYPES[job.job_type]) || undefined,
		directApply: false,
		hiringOrganization: {
			'@type': 'Organization',
			name: company.name,
			sameAs: company.website_url ?? undefined,
			logo: company.logo_url ?? undefined
		},
		jobLocation: hasJobLocation
			? {
					'@type': 'Place',
					address: {
						'@type': 'PostalAddress',
						addressLocality: locationText ?? undefined,
						addressCountry: countryCode ?? undefined
					}
				}
			: undefined,
		jobLocationType: hasRemoteRequirement ? 'TELECOMMUTE' : undefined,
		applicantLocationRequirements: hasRemoteRequirement
			? { '@type': 'Country', name: job.country_name ?? countryCode }
			: undefined,
		baseSalary:
			job.salary_min || job.salary_max
				? {
						'@type': 'MonetaryAmount',
						currency: job.salary_currency ?? 'USD',
						value: {
							'@type': 'QuantitativeValue',
							minValue: job.salary_min ?? undefined,
							maxValue: job.salary_max ?? undefined,
							unitText: 'YEAR'
						}
					}
				: undefined,
		url: `${siteUrl}/jobs/${job.id}`
	};
}

export function serializeJsonLd(value: unknown): string {
	return JSON.stringify(value)
		.replace(/</g, '\\u003c')
		.replace(/>/g, '\\u003e')
		.replace(/&/g, '\\u0026');
}

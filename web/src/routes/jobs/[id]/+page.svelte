<script lang="ts">
	import { specialtyPath } from '$lib/specialties';
	import discordLink from '$lib/data/discord-link.txt?raw';
	import { formatDate, formatSalary, timeAgo } from '$lib/format';
	import { serializeJsonLd } from '$lib/jsonld';
	import { FEATURE_REQUEST_KINDS, JOB_FEEDBACK_KINDS } from '$lib/feedback';
	import FeedbackDialog from '$lib/components/FeedbackDialog.svelte';

	let { data } = $props();

	const discord = discordLink.trim();

	const job = $derived(data.job);
	const salary = $derived(formatSalary(job.salary_min, job.salary_max, job.salary_currency));

	const categoryNames = $derived.by(() => {
		const map = new Map<string, string>();
		for (const c of data.categories ?? []) map.set(c.id, c.name);
		return map;
	});

	const categoryOptions = $derived((data.categories ?? []).map((c) => ({ id: c.id, name: c.name })));

	let reportOpen = $state(false);
	let featureOpen = $state(false);
</script>

<svelte:head>
	<title>{data.meta.title}</title>
	<meta name="description" content={data.meta.description} />
	<link rel="canonical" href="{data.siteUrl}/jobs/{job.id}" />
	{#if !data.indexable}
		<meta name="robots" content="noindex" />
	{/if}
	{#if data.jsonLd}
		{@html `<script type="application/ld+json">${serializeJsonLd(data.jsonLd)}<\/script>`}
	{/if}
</svelte:head>

<nav aria-label="Breadcrumb" class="mt-6 coord text-muted">
	<a href="/jobs" class="hover:text-accent">Jobs</a>
	<span aria-hidden="true"> / </span>
	{#if job.company}
		<span class="text-ink">{job.company.name}</span>
	{:else}
		<span class="text-ink">Listing</span>
	{/if}
</nav>

<div class="mt-3 grid gap-6 lg:grid-cols-[1fr_18rem]">
	<article class="min-w-0">
		<header class="pb-6">
			{#if !job.is_active}
				<p class="mb-4 border-l-2 border-accent pl-3 text-meta" role="status">
					<span class="font-semibold">This listing has closed.</span>
					<span class="text-muted">It's no longer on the board; the original posting may be gone too.</span>
					<a href="/jobs" class="link font-semibold">Browse open roles</a>
				</p>
			{/if}
			<h1 class="text-display leading-tight font-semibold tracking-tight text-balance">{job.title}</h1>
			<p class="mt-2 text-meta font-semibold text-muted">
				{#if job.company}<a
						href="/companies/{job.company.slug}"
						class="text-ink underline decoration-rule underline-offset-4 hover:text-accent hover:decoration-accent"
					>{job.company.name}</a>{/if}
				{#if job.location}<span aria-hidden="true">{' · '}</span>{job.location}{/if}
				{#if job.remote}<span aria-hidden="true">{' · '}</span><span class="text-ink">Remote OK</span>{/if}
			</p>
			<a
				href={job.url}
				target="_blank"
				rel="noopener noreferrer"
				class="btn btn-primary mt-5 w-full !py-3 sm:w-auto sm:!px-8 lg:hidden"
			>
				Apply at source<svg width="11" height="11" viewBox="0 0 16 16" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M6 3h7v7M13 3L6.5 9.5M11 11v2H3V5h2"/></svg>
			</a>
		</header>

		<dl
			class="coord grid grid-cols-2 gap-x-6 gap-y-3 border-y border-rule py-5 sm:grid-cols-4"
		>
			<div>
				<dt class="axis-label">Salary</dt>
				<dd class="mt-0.5 font-semibold">{salary || '—'}</dd>
			</div>
			<div>
				<dt class="axis-label">Type</dt>
				<dd class="mt-0.5">{job.job_type || '—'}</dd>
			</div>
			<div>
				<dt class="axis-label">Level</dt>
				<dd class="mt-0.5">{job.seniority ?? '—'}</dd>
			</div>
			<div>
				<dt class="axis-label">Posted</dt>
				<dd class="mt-0.5">{timeAgo(job.posted_date ?? job.created_at)}</dd>
			</div>
		</dl>

		{#if job.featured_note}
			<div class="border-b border-rule py-4">
				<p class="border-l-2 border-accent pl-3 text-meta leading-relaxed whitespace-pre-line wrap-anywhere">
					<span class="axis-label mb-1 block">Note from the YAP team</span>{job.featured_note}
				</p>
			</div>
		{/if}

		{#if job.job_categories.length > 0}
			<ul class="flex flex-wrap gap-x-4 gap-y-2 border-b border-rule py-4" aria-label="Specialties">
				{#each job.job_categories as cat (cat)}
					<li>
						<a
							href={specialtyPath(cat)}
							class="coord text-muted underline decoration-rule underline-offset-4 hover:text-accent hover:decoration-accent"
						>
							{categoryNames.get(cat) ?? cat.replaceAll('_', ' ')}
						</a>
					</li>
				{/each}
			</ul>
		{/if}

		<div class="py-7">
			{#if data.description}
				<div class="job-description max-w-none space-y-3 text-[15px] leading-relaxed [&_h2]:mt-6 [&_h2]:text-title [&_h2]:font-bold [&_h3]:mt-4 [&_h3]:font-bold [&_li]:ml-5 [&_p]:min-h-4 [&_ul]:list-disc">
					{@html data.description}
				</div>
			{:else if data.plainDescription}
				<p class="max-w-none whitespace-pre-line text-[15px] leading-relaxed">
					{data.plainDescription}
				</p>
			{:else}
				<p class="text-meta text-muted">
					The employer didn't include a description — follow the link to see the full posting.
				</p>
			{/if}

			<p class="coord mt-8 border-t border-rule pt-4 text-muted">
				Scraped {formatDate(job.scraped_at)}
				{#if job.source === 'community'}
					· <span class="font-bold">Community submission, reviewed by moderators</span>
					{#if job.expires_date}· expires {formatDate(job.expires_date)}{/if}
				{/if}
			</p>
		</div>
	</article>

	<aside class="flex h-fit flex-col gap-3 lg:sticky lg:top-20">
		<a
			href={job.url}
			target="_blank"
			rel="noopener noreferrer"
			class="btn btn-primary w-full !py-3.5 !text-base"
		>
			Apply at source<svg width="11" height="11" viewBox="0 0 16 16" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M6 3h7v7M13 3L6.5 9.5M11 11v2H3V5h2"/></svg>
		</a>
		{#if job.featured}
			<p class="mt-1 border-l-2 border-accent pl-3 text-meta text-muted">
				<span class="font-bold text-accent">Featured listing.</span>
				The Young Audio Professionals team is highlighting this role on the front page.
			</p>
		{:else if job.is_active}
			<button type="button" class="btn btn-quiet mt-1 w-full" onclick={() => (featureOpen = true)}>
				Request a feature
			</button>
		{/if}
		<button type="button" class="btn btn-quiet w-full" onclick={() => (reportOpen = true)}>
			Report an issue
		</button>
		{#if discord}
			<div class="mt-2 border-t border-rule pt-4">
				<p class="axis-label">YAP Discord</p>
				<p class="mt-1.5 text-meta leading-relaxed text-muted">
					Thinking about applying? Ask for resume or portfolio feedback, or see if someone in the
					community works here.
				</p>
				<a
					href={discord}
					target="_blank"
					rel="noopener noreferrer"
					class="link mt-2 inline-block text-meta font-semibold"
				>
					Join the Discord<span class="sr-only"> (opens in a new tab)</span>
				</a>
			</div>
		{/if}
	</aside>
</div>

<FeedbackDialog
	mode="job"
	jobId={job.id}
	jobTitle={job.title}
	kinds={JOB_FEEDBACK_KINDS}
	categories={categoryOptions}
	bind:open={reportOpen}
/>

<FeedbackDialog
	mode="job"
	jobId={job.id}
	jobTitle={job.title}
	kinds={FEATURE_REQUEST_KINDS}
	intro="Ask the team to put this role on the front page. Pick how long, and if you're the one hiring, add a note candidates should see — the team reviews every request and may edit it."
	bind:open={featureOpen}
/>

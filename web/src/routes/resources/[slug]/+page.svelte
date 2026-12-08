<script lang="ts">
	import { formatDate } from '$lib/format';
	import discordLink from '$lib/data/discord-link.txt?raw';
	import { serializeJsonLd } from '$lib/jsonld';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	const discord = discordLink.trim();

	const resource = $derived(data.resource);
	const isInterviewPrep = $derived(resource.category === 'interview-prep');
	const categoryLabel = $derived(
		resource.category === 'interview-prep'
			? 'Interview prep'
			: resource.category === 'career-guide'
				? 'Career guide'
				: resource.category.replaceAll('-', ' ')
	);
</script>

<svelte:head>
	<title>{data.meta.title}</title>
	<meta name="description" content={data.meta.description} />
	<link rel="canonical" href="{data.siteUrl}/resources/{resource.slug}" />
	<meta property="og:type" content="article" />
	{@html `<script type="application/ld+json">${serializeJsonLd(data.jsonLd)}<\/script>`}
</svelte:head>

<nav aria-label="Breadcrumb" class="mt-6 coord text-muted">
	<a href="/resources" class="hover:text-accent">Resources</a>
	{#if isInterviewPrep}
		<span aria-hidden="true"> / </span>
		<a href="/resources/interview-prep" class="hover:text-accent">Interview prep</a>
	{/if}
	<span aria-hidden="true"> / </span>
	<span class="text-ink">{resource.title}</span>
</nav>

<div class="mt-4 mb-20 grid gap-10 lg:grid-cols-[minmax(0,1fr)_16rem]">
	<article class="min-w-0">
		<header>
			<p class="axis-label">{categoryLabel}</p>
			<h1 class="mt-2 text-display font-light leading-tight tracking-tight text-balance">
				{resource.title}
			</h1>
			{#if resource.summary}
				<p class="mt-4 max-w-[68ch] text-body leading-relaxed text-muted">
					{resource.summary}
				</p>
			{/if}
			<dl class="coord mt-6 flex flex-wrap gap-x-6 gap-y-2 border-y border-rule py-3.5 text-muted">
				<div class="flex items-baseline gap-2">
					<dt class="axis-label">Read time</dt>
					<dd class="text-ink">{data.readTime} min</dd>
				</div>
				<div class="flex items-baseline gap-2">
					<dt class="axis-label">Updated</dt>
					<dd class="text-ink">{formatDate(resource.updated_at)}</dd>
				</div>
				{#if data.headings.length > 0}
					<div class="flex items-baseline gap-2">
						<dt class="axis-label">Sections</dt>
						<dd class="text-ink">{data.headings.length}</dd>
					</div>
				{/if}
			</dl>
		</header>

		{#if data.headings.length > 0}
			<details class="mt-6 border-b border-rule pb-5 lg:hidden">
				<summary class="axis-label cursor-pointer">On this page</summary>
				<nav aria-label="Table of contents" class="mt-3">
					<ul class="space-y-2 border-l border-rule pl-3 text-meta">
						{#each data.headings as heading (heading.id)}
							<li class={heading.level === 3 ? 'pl-3' : ''}>
								<a href="#{heading.id}" class="text-muted hover:text-accent hover:underline">
									{heading.text}
								</a>
							</li>
						{/each}
					</ul>
				</nav>
			</details>
		{/if}

		<div class="resource-prose mt-8 max-w-[68ch]">
			{@html data.html}
		</div>

		{#if data.prev || data.next}
			<nav
				aria-label="Adjacent guides"
				class="mt-16 grid gap-4 border-t border-rule pt-8 sm:grid-cols-2"
			>
				{#if data.prev}
					<a
						href="/resources/{data.prev.slug}"
						class="group -mx-2 block px-2 py-3 transition-colors hover:bg-ground-tint"
					>
						<span class="axis-label block">Previous guide</span>
						<span class="mt-1 block text-meta font-semibold group-hover:text-accent group-hover:underline">
							{data.prev.title}
						</span>
					</a>
				{:else}
					<div></div>
				{/if}

				{#if data.next}
					<a
						href="/resources/{data.next.slug}"
						class="group -mx-2 block px-2 py-3 transition-colors hover:bg-ground-tint sm:text-right"
					>
						<span class="axis-label block">Next guide</span>
						<span class="mt-1 block text-meta font-semibold group-hover:text-accent group-hover:underline">
							{data.next.title}
						</span>
					</a>
				{/if}
			</nav>
		{/if}

		<section class="mt-12 flex flex-wrap items-center justify-between gap-4 border-t border-rule pt-8">
			<div>
				<h2 class="text-title font-semibold tracking-tight">Ready to apply?</h2>
				<p class="mt-1 max-w-[56ch] text-meta text-muted">
					Filter open roles on the board, or ask for resume and interview feedback in the Young
					Audio Professionals Discord.
				</p>
			</div>
			<div class="flex flex-wrap gap-3">
				<a href="/jobs" class="btn btn-primary">Browse open jobs</a>
				{#if discord}
					<a
						href={discord}
						target="_blank"
						rel="noopener noreferrer"
						class="btn btn-quiet"
					>
						Join the Discord<span class="sr-only"> (opens in a new tab)</span>
					</a>
				{/if}
			</div>
		</section>
	</article>

	<aside class="hidden lg:block">
		<div class="sticky top-24 space-y-8">
			{#if data.headings.length > 0}
				<nav aria-label="On this page">
					<p class="axis-label">On this page</p>
					<ul class="mt-3 space-y-2 border-l border-rule pl-3 text-meta">
						{#each data.headings as heading (heading.id)}
							<li class={heading.level === 3 ? 'pl-3 text-coord' : ''}>
								<a
									href="#{heading.id}"
									class="block leading-snug text-muted transition-colors hover:text-accent hover:underline"
								>
									{heading.text}
								</a>
							</li>
						{/each}
					</ul>
				</nav>
			{/if}

			<div class="border-t border-rule pt-6">
				<p class="axis-label">Live job board</p>
				<p class="mt-2 text-meta leading-relaxed text-muted">
					See what audio teams are hiring for right now across hardware, DSP, acoustics, and live
					sound.
				</p>
				<a href="/jobs" class="btn btn-primary mt-4 w-full">Browse open jobs</a>
				{#if isInterviewPrep}
					<a href="/resources/interview-prep" class="btn btn-quiet mt-2 w-full">
						Full study track
					</a>
				{/if}
			</div>
		</div>
	</aside>
</div>

<style>
	.resource-prose :global(h2) {
		margin-top: 2.75rem;
		font-size: var(--text-title);
		font-weight: 600;
		line-height: 1.25;
		letter-spacing: -0.01em;
		scroll-margin-top: 5.5rem;
	}

	.resource-prose :global(h2:first-child) {
		margin-top: 0;
	}

	.resource-prose :global(h3) {
		margin-top: 2rem;
		font-size: var(--text-body);
		font-weight: 600;
		line-height: 1.35;
		scroll-margin-top: 5.5rem;
	}

	.resource-prose :global(h4) {
		margin-top: 1.5rem;
		font-size: var(--text-meta);
		font-weight: 600;
		line-height: 1.4;
		scroll-margin-top: 5.5rem;
	}

	.resource-prose :global(p) {
		margin-top: 1rem;
		font-size: var(--text-body);
		line-height: 1.65;
	}

	.resource-prose :global(ul),
	.resource-prose :global(ol) {
		margin-top: 1rem;
		padding-left: 1.35rem;
	}

	.resource-prose :global(ul) {
		list-style-type: disc;
	}

	.resource-prose :global(ol) {
		list-style-type: decimal;
	}

	.resource-prose :global(li) {
		margin-top: 0.45rem;
		line-height: 1.6;
	}

	.resource-prose :global(li > ul) {
		margin-top: 0.45rem;
		list-style-type: circle;
	}

	.resource-prose :global(strong) {
		font-weight: 600;
	}

	.resource-prose :global(a) {
		color: var(--color-accent);
		text-decoration: underline;
		text-underline-offset: 0.18em;
	}

	.resource-prose :global(a:hover) {
		color: var(--color-ink);
	}

	.resource-prose :global(code) {
		font-family: var(--font-sans);
		font-variation-settings: 'MONO' 1;
		font-size: 0.85em;
		background-color: var(--color-ground-tint);
		border: 1px solid var(--color-rule);
		padding: 0.08em 0.32em;
	}

	.resource-prose :global(pre) {
		margin-top: 1.25rem;
		overflow-x: auto;
		background-color: var(--color-ground-tint);
		border: 1px solid var(--color-rule);
		padding: 1rem;
	}

	.resource-prose :global(pre code) {
		display: block;
		border: 0;
		background-color: transparent;
		padding: 0;
		font-size: var(--text-meta);
		line-height: 1.6;
	}

	.resource-prose :global(blockquote) {
		margin-top: 1.25rem;
		border-left: 2px solid var(--color-accent);
		padding-left: 1rem;
		color: var(--color-muted);
	}

	.resource-prose :global(blockquote p) {
		margin-top: 0;
	}

	.resource-prose :global(hr) {
		margin-top: 2rem;
		margin-bottom: 2rem;
		border: 0;
		border-top: 1px solid var(--color-rule);
	}

	.resource-prose :global(.md-table-wrap) {
		margin-top: 1.25rem;
		overflow-x: auto;
	}

	.resource-prose :global(table) {
		width: 100%;
		border-collapse: collapse;
		text-align: left;
		font-size: var(--text-meta);
	}

	.resource-prose :global(th) {
		font-variation-settings: 'MONO' 1;
		font-size: var(--text-coord);
		font-weight: 500;
		color: var(--color-muted);
		border-bottom: 1px solid var(--color-muted);
		padding: 0.6rem 0.75rem 0.6rem 0;
		white-space: nowrap;
	}

	.resource-prose :global(td) {
		border-bottom: 1px solid var(--color-rule);
		padding: 0.65rem 0.75rem 0.65rem 0;
		vertical-align: top;
		line-height: 1.5;
	}
</style>

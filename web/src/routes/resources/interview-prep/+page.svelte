<script lang="ts">
	import discordLink from '$lib/data/discord-link.txt?raw';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	const discord = discordLink.trim();

	function padPart(idx: number): string {
		return `Part ${String(idx + 1).padStart(2, '0')}`;
	}
</script>

<svelte:head>
	<title>{data.meta.title}</title>
	<meta name="description" content={data.meta.description} />
	<link rel="canonical" href="{data.siteUrl}/resources/interview-prep" />
</svelte:head>

<div class="mx-auto mt-6 mb-20 max-w-4xl">
	<nav aria-label="Breadcrumb" class="coord text-muted">
		<a href="/resources" class="hover:text-accent">Resources</a>
		<span aria-hidden="true"> / </span>
		<span class="text-ink">Interview prep</span>
	</nav>

	<header class="mt-4">
		<p class="axis-label">Structured study track</p>
		<h1 class="mt-2 text-display font-light tracking-tight text-balance">
			Audio engineering interview prep.
		</h1>
		<p class="mt-4 max-w-[68ch] text-body leading-relaxed text-muted">
			Work straight through from general signal-chain screens to your specialty rounds: DSP,
			acoustics, live sound assessments, real-time C++ coding, and what audio employers look for.
		</p>

		<dl class="mt-8 grid grid-cols-2 gap-6 border-y border-rule py-5 sm:grid-cols-3">
			<div>
				<dt class="axis-label">Modules</dt>
				<dd class="coord mt-1 text-ink">{data.guides.length} guides</dd>
			</div>
			<div>
				<dt class="axis-label">Reading time</dt>
				<dd class="coord mt-1 text-ink">
					{data.totalReadTime > 0 ? `~${data.totalReadTime} min total` : '-'}
				</dd>
			</div>
			<div class="col-span-2 sm:col-span-1">
				<dt class="axis-label">Recommended start</dt>
				<dd class="mt-1 text-meta">
					{#if data.guides.length > 0}
						<a href="/resources/{data.guides[0].slug}" class="link font-semibold">
							Begin Part 01
						</a>
					{:else}
						<span class="coord text-muted">-</span>
					{/if}
				</dd>
			</div>
		</dl>
	</header>

	{#if data.unavailable}
		<div class="py-16" role="alert">
			<p class="text-title font-semibold">We couldn't load the study track just now.</p>
			<p class="mt-2 max-w-[64ch] text-meta text-muted">
				The resources service didn't answer. Refresh in a moment to try again.
			</p>
		</div>
	{:else if data.guides.length === 0}
		<div class="py-16">
			<p class="text-title font-semibold">No interview prep guides are published yet.</p>
			<a href="/resources" class="btn btn-quiet mt-6">Back to resources</a>
		</div>
	{:else}
		<ol class="mt-10 divide-y divide-rule border-b border-rule">
			{#each data.guides as guide, i (guide.slug)}
				<li>
					<a
						href="/resources/{guide.slug}"
						class="group -mx-2 flex flex-col gap-2 px-2 py-6 transition-colors hover:bg-ground-tint sm:flex-row sm:items-baseline sm:gap-8"
					>
						<span class="coord w-16 shrink-0 text-muted">{padPart(i)}</span>
						<span class="min-w-0 flex-1">
							<span
								class="block text-title font-semibold leading-snug group-hover:text-accent group-hover:underline"
							>
								{guide.title}
							</span>
							{#if guide.summary}
								<span class="mt-2 block max-w-[62ch] text-body leading-relaxed text-muted">
									{guide.summary}
								</span>
							{/if}
						</span>
						<span class="coord shrink-0 text-muted sm:ml-auto">
							{guide.read_time ? `${guide.read_time} min read` : 'Read'}
						</span>
					</a>
				</li>
			{/each}
		</ol>
	{/if}

	<section class="mt-16 border-t border-rule pt-10 flex flex-wrap items-center justify-between gap-4">
		<div>
			<h2 class="text-title font-semibold tracking-tight">Need portfolio or salary prep too?</h2>
			<p class="mt-1.5 text-meta text-muted">
				Pair technical prep with demo reel checklists and audio industry compensation bands.
			</p>
		</div>
		<div class="flex flex-wrap gap-3">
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
			<a href="/resources" class="btn btn-quiet">All career resources</a>
			<a href="/jobs" class="btn btn-primary">Browse open jobs</a>
		</div>
	</section>
</div>

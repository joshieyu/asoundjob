<script lang="ts">
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	function padIndex(idx: number): string {
		return String(idx + 1).padStart(2, '0');
	}

	function readLabel(minutes: number | null): string {
		if (!minutes) return 'Guide';
		return `${minutes} min read`;
	}

	const coordinates = $derived.by(() => {
		const parts = [`${data.total} ${data.total === 1 ? 'guide' : 'guides'}`];
		if (data.interviewPrep.length > 0) parts.push(`${data.interviewPrep.length} interview prep`);
		if (data.careerGuides.length > 0) parts.push(`${data.careerGuides.length} career guides`);
		return parts.join(' · ');
	});
</script>

<svelte:head>
	<title>{data.meta.title}</title>
	<meta name="description" content={data.meta.description} />
	<link rel="canonical" href="{data.siteUrl}/resources" />
</svelte:head>

<div class="mx-auto mt-10 mb-20 max-w-4xl sm:mt-16">
	<header>
		<p class="axis-label">Career resources</p>
		<h1 class="mt-2 text-display font-light tracking-tight text-balance">
			Field notes for audio careers.
		</h1>
		<p class="mt-5 max-w-[68ch] text-body leading-relaxed text-muted">
			Practical notes written for Young Audio Professionals across DSP, acoustics, live sound,
			hardware, and audio software, without generic career filler.
		</p>
		<div class="mt-6 flex flex-wrap items-center gap-x-6 gap-y-3 border-y border-rule py-3.5">
			<p class="coord text-muted">{coordinates}</p>
			<a href="/resources/interview-prep" class="link text-meta font-semibold sm:ml-auto">
				Open interview prep track
			</a>
		</div>
	</header>

	{#if data.unavailable}
		<div class="py-16" role="alert">
			<p class="text-title font-semibold">We couldn't load the resource library just now.</p>
			<p class="mt-2 max-w-[64ch] text-meta text-muted">
				The resources service didn't answer. Refresh in a moment and the guides should appear.
			</p>
		</div>
	{:else if data.total === 0}
		<div class="py-16">
			<p class="text-title font-semibold">No guides published yet.</p>
			<p class="mt-2 max-w-[64ch] text-meta text-muted">
				Check back shortly or browse open roles on the board in the meantime.
			</p>
			<a href="/jobs" class="btn btn-primary mt-6">Browse open jobs</a>
		</div>
	{:else}
		{#if data.interviewPrep.length > 0}
			<section class="mt-16" aria-labelledby="section-interview-prep">
				<div class="flex flex-wrap items-end justify-between gap-4 pb-5">
					<div>
						<h2 id="section-interview-prep" class="text-title font-semibold tracking-tight">
							Interview prep
						</h2>
						<p class="mt-1.5 max-w-[60ch] text-meta text-muted">
							Six structured technical guides covering signal chains, DSP, acoustics, live
							assessments, real-time C++, and company expectations.
						</p>
					</div>
					<a href="/resources/interview-prep" class="btn btn-quiet shrink-0">
						View study track
					</a>
				</div>

				<ol class="divide-y divide-rule border-y border-rule">
					{#each data.interviewPrep as guide, i (guide.slug)}
						<li>
							<a
								href="/resources/{guide.slug}"
								class="group -mx-2 flex flex-col gap-1.5 px-2 py-5 transition-colors hover:bg-ground-tint sm:flex-row sm:items-baseline sm:gap-6"
							>
								<span class="coord w-8 shrink-0 text-muted">{padIndex(i)}</span>
								<span class="min-w-0 flex-1">
									<span
										class="block text-title font-semibold leading-snug group-hover:text-accent group-hover:underline"
									>
										{guide.title}
									</span>
									{#if guide.summary}
										<span class="mt-1.5 block max-w-[62ch] text-body leading-relaxed text-muted">
											{guide.summary}
										</span>
									{/if}
								</span>
								<span class="coord shrink-0 text-muted sm:ml-auto">
									{readLabel(guide.read_time)}
								</span>
							</a>
						</li>
					{/each}
				</ol>
			</section>
		{/if}

		{#if data.careerGuides.length > 0}
			<section class="mt-16" aria-labelledby="section-career-guides">
				<div class="pb-5">
					<h2 id="section-career-guides" class="text-title font-semibold tracking-tight">
						Career guides
					</h2>
					<p class="mt-1.5 max-w-[60ch] text-meta text-muted">
						Portfolios, demo reels, compensation benchmarks, and offer negotiation across every
						sector of the audio industry.
					</p>
				</div>

				<ol class="divide-y divide-rule border-y border-rule">
					{#each data.careerGuides as guide, i (guide.slug)}
						<li>
							<a
								href="/resources/{guide.slug}"
								class="group -mx-2 flex flex-col gap-1.5 px-2 py-5 transition-colors hover:bg-ground-tint sm:flex-row sm:items-baseline sm:gap-6"
							>
								<span class="coord w-8 shrink-0 text-muted">
									{padIndex(data.interviewPrep.length + i)}
								</span>
								<span class="min-w-0 flex-1">
									<span
										class="block text-title font-semibold leading-snug group-hover:text-accent group-hover:underline"
									>
										{guide.title}
									</span>
									{#if guide.summary}
										<span class="mt-1.5 block max-w-[62ch] text-body leading-relaxed text-muted">
											{guide.summary}
										</span>
									{/if}
								</span>
								<span class="coord shrink-0 text-muted sm:ml-auto">
									{readLabel(guide.read_time)}
								</span>
							</a>
						</li>
					{/each}
				</ol>
			</section>
		{/if}

		{#if data.otherGuides.length > 0}
			<section class="mt-16" aria-labelledby="section-more-guides">
				<div class="pb-5">
					<h2 id="section-more-guides" class="text-title font-semibold tracking-tight">
						More guides
					</h2>
				</div>

				<ul class="divide-y divide-rule border-y border-rule">
					{#each data.otherGuides as guide (guide.slug)}
						<li>
							<a
								href="/resources/{guide.slug}"
								class="group -mx-2 flex flex-col gap-1.5 px-2 py-5 transition-colors hover:bg-ground-tint sm:flex-row sm:items-baseline sm:gap-6"
							>
								<span class="min-w-0 flex-1">
									<span
										class="block text-title font-semibold leading-snug group-hover:text-accent group-hover:underline"
									>
										{guide.title}
									</span>
									{#if guide.summary}
										<span class="mt-1.5 block max-w-[62ch] text-body leading-relaxed text-muted">
											{guide.summary}
										</span>
									{/if}
								</span>
								<span class="coord shrink-0 text-muted sm:ml-auto">
									{readLabel(guide.read_time)}
								</span>
							</a>
						</li>
					{/each}
				</ul>
			</section>
		{/if}
	{/if}

	<section class="mt-20 border-t border-rule pt-10">
		<h2 class="text-title font-semibold tracking-tight">Put this to work on the board</h2>
		<p class="mt-2 max-w-[62ch] text-body leading-relaxed text-muted">
			Listings refresh nightly across audio hardware, DSP, acoustics, live sound, game audio, and
			streaming teams.
		</p>
		<div class="mt-6 flex flex-wrap gap-3">
			<a href="/jobs" class="btn btn-primary">Browse open jobs</a>
			<a href="/jobs?seniority=internship%2Centry" class="btn btn-quiet">
				Internships & early career
			</a>
		</div>
	</section>
</div>

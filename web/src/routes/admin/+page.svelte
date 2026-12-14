<script lang="ts">
	import { clientApi } from '$lib/client';

	interface Stats {
		total_active_jobs: number;
		total_companies: number;
		verified_companies: number;
		companies_with_board_jobs: number;
		pending_submissions: number;
		jobs_by_seniority: Record<string, number>;
		remote_jobs: number;
		last_scrape_at: string | null;
	}

	interface TrafficPoint {
		day: string;
		views: number;
		visitors: number;
	}

	interface TrafficRow {
		label: string;
		views: number;
		visitors: number;
	}

	interface TrafficStats {
		days: number;
		today_views: number;
		today_visitors: number;
		period_views: number;
		period_visitors: number;
		daily: TrafficPoint[];
		top_pages: TrafficRow[];
		top_referrers: TrafficRow[];
	}

	let stats = $state<Stats | null>(null);
	let traffic = $state<TrafficStats | null>(null);
	let trafficDays = $state(30);
	let trafficError = $state('');
	let error = $state('');

	$effect(() => {
		clientApi<Stats>('/api/admin/stats')
			.then((s) => (stats = s))
			.catch((e) => (error = e instanceof Error ? e.message : 'Failed to load'));
	});

	$effect(() => {
		const days = trafficDays;
		trafficError = '';
		clientApi<TrafficStats>(`/api/admin/traffic?days=${days}`)
			.then((t) => (traffic = t))
			.catch((e) => (trafficError = e instanceof Error ? e.message : 'Failed to load traffic'));
	});

	const maxDailyViews = $derived.by(() => {
		if (!traffic || traffic.daily.length === 0) return 1;
		return Math.max(1, ...traffic.daily.map((d) => d.views));
	});

	const cards = $derived.by(() => {
		if (!stats) return [];
		return [
			['Active jobs', stats.total_active_jobs],
			['Companies', stats.total_companies],
			['Verified', stats.verified_companies],
			['Companies on board', stats.companies_with_board_jobs],
			['Pending submissions', stats.pending_submissions],
			['Remote jobs', stats.remote_jobs]
		] as const;
	});
</script>

{#if error}
	<p class="mt-10 text-meta font-semibold text-ink" role="alert">{error}</p>
{:else if !stats}
	<p class="mt-10 text-meta text-muted">Loading…</p>
{:else}
	<dl class="mt-10 grid grid-cols-2 gap-x-6 gap-y-8 sm:grid-cols-3 lg:grid-cols-6">
		{#each cards as [label, value] (label)}
			<div class="flex flex-col-reverse">
				<dt class="axis-label mt-1">{label}</dt>
				<dd class="text-title font-semibold tabular-nums">{value.toLocaleString('en-US')}</dd>
			</div>
		{/each}
	</dl>

	<section class="mt-14 border-t border-rule pt-10">
		<div class="flex flex-wrap items-baseline justify-between gap-4">
			<div>
				<h2 class="text-title font-semibold">Traffic</h2>
				<p class="mt-1 text-meta text-muted">
					Cookie-free pageviews and daily unique visitors (bots and admin pages excluded).
				</p>
			</div>
			<div class="flex items-center gap-4">
				{#each [7, 30, 90] as d (d)}
					<button
						type="button"
						class={trafficDays === d
							? 'coord border-b border-accent pb-0.5 text-accent'
							: 'coord border-b border-transparent pb-0.5 text-muted transition-colors hover:border-rule hover:text-ink'}
						onclick={() => (trafficDays = d)}
					>
						{d}d
					</button>
				{/each}
			</div>
		</div>

		{#if trafficError}
			<p class="mt-6 text-meta text-muted" role="alert">{trafficError}</p>
		{:else if !traffic}
			<p class="mt-6 text-meta text-muted">Loading traffic…</p>
		{:else}
			<dl class="mt-6 grid grid-cols-2 gap-x-6 gap-y-6 sm:grid-cols-4">
				<div class="flex flex-col-reverse">
					<dt class="axis-label mt-1">Today views</dt>
					<dd class="text-title font-semibold tabular-nums">
						{traffic.today_views.toLocaleString('en-US')}
					</dd>
				</div>
				<div class="flex flex-col-reverse">
					<dt class="axis-label mt-1">Today visitors</dt>
					<dd class="text-title font-semibold tabular-nums">
						{traffic.today_visitors.toLocaleString('en-US')}
					</dd>
				</div>
				<div class="flex flex-col-reverse">
					<dt class="axis-label mt-1">{traffic.days}d views</dt>
					<dd class="text-title font-semibold tabular-nums">
						{traffic.period_views.toLocaleString('en-US')}
					</dd>
				</div>
				<div class="flex flex-col-reverse">
					<dt class="axis-label mt-1">{traffic.days}d visitors</dt>
					<dd class="text-title font-semibold tabular-nums">
						{traffic.period_visitors.toLocaleString('en-US')}
					</dd>
				</div>
			</dl>

			<div class="mt-8 border-y border-rule py-4">
				<div class="flex h-28 items-end gap-1" role="img" aria-label="Daily traffic chart">
					{#each traffic.daily as point (point.day)}
						{@const viewPct = Math.round((point.views / maxDailyViews) * 100)}
						{@const visPct = Math.round((point.visitors / maxDailyViews) * 100)}
						<div
							class="relative flex h-full flex-1 items-end"
							title="{point.day}: {point.views} views, {point.visitors} visitors"
						>
							<div
								class="w-full bg-rule transition-all"
								style="height: {point.views > 0 ? Math.max(4, viewPct) : 0}%"
							></div>
							<div
								class="absolute inset-x-0 bottom-0 bg-accent transition-all"
								style="height: {point.visitors > 0 ? Math.max(4, visPct) : 0}%"
							></div>
						</div>
					{/each}
				</div>
				{#if traffic.daily.length > 0}
					<div class="coord mt-2 flex justify-between text-muted">
						<span>{traffic.daily[0].day}</span>
						<span>blue: unique visitors · gray: pageviews</span>
						<span>{traffic.daily[traffic.daily.length - 1].day}</span>
					</div>
				{/if}
			</div>

			<div class="mt-8 grid gap-10 lg:grid-cols-2">
				<div>
					<h3 class="axis-label">Top pages ({traffic.days}d)</h3>
					{#if traffic.top_pages.length === 0}
						<p class="mt-3 text-meta text-muted">No pageviews recorded yet.</p>
					{:else}
						<table class="mt-3 w-full border-collapse text-left text-meta">
							<thead>
								<tr class="border-b border-rule text-muted">
									<th class="coord py-1.5 font-medium">Path</th>
									<th class="coord py-1.5 text-right font-medium">Views</th>
									<th class="coord py-1.5 text-right font-medium">Visitors</th>
								</tr>
							</thead>
							<tbody class="divide-y divide-rule">
								{#each traffic.top_pages as row (row.label)}
									<tr>
										<td class="max-w-[16rem] truncate py-1.5 pr-3 coord">
											{#if row.label.startsWith('/')}
												<a
													href={row.label}
													target="_blank"
													rel="noopener noreferrer"
													class="hover:text-accent hover:underline"
												>
													{row.label}
												</a>
											{:else}
												{row.label}
											{/if}
										</td>
										<td class="py-1.5 pl-2 text-right tabular-nums">{row.views}</td>
										<td class="py-1.5 pl-4 text-right tabular-nums text-muted">{row.visitors}</td>
									</tr>
								{/each}
							</tbody>
						</table>
					{/if}
				</div>

				<div>
					<h3 class="axis-label">Top referrers ({traffic.days}d)</h3>
					{#if traffic.top_referrers.length === 0}
						<p class="mt-3 text-meta text-muted">No referrers recorded yet.</p>
					{:else}
						<table class="mt-3 w-full border-collapse text-left text-meta">
							<thead>
								<tr class="border-b border-rule text-muted">
									<th class="coord py-1.5 font-medium">Source</th>
									<th class="coord py-1.5 text-right font-medium">Views</th>
									<th class="coord py-1.5 text-right font-medium">Visitors</th>
								</tr>
							</thead>
							<tbody class="divide-y divide-rule">
								{#each traffic.top_referrers as row (row.label)}
									<tr>
										<td class="max-w-[16rem] truncate py-1.5 pr-3 coord">{row.label}</td>
										<td class="py-1.5 pl-2 text-right tabular-nums">{row.views}</td>
										<td class="py-1.5 pl-4 text-right tabular-nums text-muted">{row.visitors}</td>
									</tr>
								{/each}
							</tbody>
						</table>
					{/if}
				</div>
			</div>
		{/if}
	</section>

	<section class="mt-14">
		<h2 class="text-title font-semibold">Jobs by level</h2>
		<dl class="mt-4 flex flex-wrap gap-x-8 gap-y-4">
			{#each Object.entries(stats.jobs_by_seniority) as [level, count] (level)}
				<div>
					<dt class="axis-label">{level}</dt>
					<dd class="mt-0.5 text-meta font-semibold tabular-nums">{count}</dd>
				</div>
			{/each}
		</dl>
		<p class="mt-6 text-meta text-muted">
			Last scrape started: {stats.last_scrape_at ? new Date(stats.last_scrape_at).toLocaleString() : 'never'}
		</p>
	</section>

	<section class="mt-14">
		<h2 class="text-title font-semibold">User feedback</h2>
		<p class="mt-2 max-w-prose text-meta text-muted">
			Review reported job listings and general site feedback from visitors.
		</p>
		<a href="/admin/feedback" class="btn btn-quiet mt-4">Open feedback queue<svg width="12" height="12" viewBox="0 0 16 16" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M3 8h10M9 4l4 4-4 4"/></svg></a>
	</section>
{/if}

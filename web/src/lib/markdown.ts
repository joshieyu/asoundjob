export interface MarkdownHeading {
	id: string;
	text: string;
	level: number;
}

export interface RenderedMarkdown {
	html: string;
	headings: MarkdownHeading[];
}

function escapeHtml(value: string): string {
	let out = '';
	for (let i = 0; i < value.length; i++) {
		const ch = value[i];
		if (ch === '&') out += '&amp;';
		else if (ch === '<') out += '&lt;';
		else if (ch === '>') out += '&gt;';
		else if (ch === '"') out += '&quot;';
		else if (ch === "'") out += '&#39;';
		else out += ch;
	}
	return out;
}

function isSafeUrl(raw: string): boolean {
	const trimmed = raw.trim();
	if (!trimmed || trimmed.length > 2048) return false;
	for (let i = 0; i < trimmed.length; i++) {
		const code = trimmed.charCodeAt(i);
		if (code <= 0x20 || code === 0x7f) return false;
	}
	const lower = trimmed.toLowerCase();
	if (lower.startsWith('https://') || lower.startsWith('http://')) {
		return true;
	}
	if (trimmed.startsWith('/') && !trimmed.startsWith('//')) {
		return true;
	}
	return false;
}

function isExternalUrl(url: string): boolean {
	const lower = url.trim().toLowerCase();
	return lower.startsWith('https://') || lower.startsWith('http://');
}

function stripInlineSyntax(text: string): string {
	let out = '';
	let i = 0;
	while (i < text.length) {
		if (text[i] === '`') {
			const end = text.indexOf('`', i + 1);
			if (end !== -1) {
				out += text.slice(i + 1, end);
				i = end + 1;
				continue;
			}
		}
		if (text[i] === '[') {
			const closeBracket = text.indexOf(']', i + 1);
			if (closeBracket !== -1 && text[closeBracket + 1] === '(') {
				const closeParen = text.indexOf(')', closeBracket + 2);
				if (closeParen !== -1) {
					out += stripInlineSyntax(text.slice(i + 1, closeBracket));
					i = closeParen + 1;
					continue;
				}
			}
		}
		if (text[i] === '*' && text[i + 1] === '*') {
			const end = text.indexOf('**', i + 2);
			if (end !== -1) {
				out += stripInlineSyntax(text.slice(i + 2, end));
				i = end + 2;
				continue;
			}
		}
		if (text[i] === '*' && text[i + 1] !== ' ' && text[i + 1] !== '*') {
			const end = text.indexOf('*', i + 1);
			if (end !== -1 && text[end - 1] !== ' ') {
				out += stripInlineSyntax(text.slice(i + 1, end));
				i = end + 1;
				continue;
			}
		}
		out += text[i];
		i += 1;
	}
	return out.trim();
}

function slugifyHeading(text: string, seen: Map<string, number>): string {
	const lower = text.toLowerCase();
	let base = '';
	let lastDash = true;
	for (let i = 0; i < lower.length && base.length < 80; i++) {
		const code = lower.charCodeAt(i);
		const isAlphaNum =
			(code >= 97 && code <= 122) || (code >= 48 && code <= 57);
		if (isAlphaNum) {
			base += lower[i];
			lastDash = false;
		} else if (!lastDash) {
			base += '-';
			lastDash = true;
		}
	}
	while (base.endsWith('-')) {
		base = base.slice(0, -1);
	}
	if (!base) base = 'section';
	const count = seen.get(base) ?? 0;
	seen.set(base, count + 1);
	return count === 0 ? base : `${base}-${count + 1}`;
}

function renderInline(text: string): string {
	let out = '';
	let i = 0;
	while (i < text.length) {
		const ch = text[i];

		if (ch === '`') {
			const end = text.indexOf('`', i + 1);
			if (end !== -1) {
				out += `<code>${escapeHtml(text.slice(i + 1, end))}</code>`;
				i = end + 1;
				continue;
			}
		}

		if (ch === '[') {
			const closeBracket = text.indexOf(']', i + 1);
			if (closeBracket !== -1 && text[closeBracket + 1] === '(') {
				const closeParen = text.indexOf(')', closeBracket + 2);
				if (closeParen !== -1) {
					const label = text.slice(i + 1, closeBracket);
					const href = text.slice(closeBracket + 2, closeParen).trim();
					const renderedLabel = renderInline(label);
					if (isSafeUrl(href)) {
						const safeHref = escapeHtml(href);
						const attrs = isExternalUrl(href)
							? ' target="_blank" rel="noopener noreferrer"'
							: '';
						out += `<a href="${safeHref}"${attrs}>${renderedLabel}</a>`;
					} else {
						out += renderedLabel;
					}
					i = closeParen + 1;
					continue;
				}
			}
		}

		if (ch === '*' && text[i + 1] === '*') {
			const end = text.indexOf('**', i + 2);
			if (end !== -1 && end > i + 2) {
				out += `<strong>${renderInline(text.slice(i + 2, end))}</strong>`;
				i = end + 2;
				continue;
			}
		}

		if (ch === '*' && text[i + 1] !== ' ' && text[i + 1] !== '*') {
			const end = text.indexOf('*', i + 1);
			if (end !== -1 && end > i + 1 && text[end - 1] !== ' ') {
				out += `<em>${renderInline(text.slice(i + 1, end))}</em>`;
				i = end + 1;
				continue;
			}
		}

		out += escapeHtml(ch);
		i += 1;
	}
	return out;
}

function leadingSpaces(line: string): number {
	let n = 0;
	while (n < line.length && line[n] === ' ') n += 1;
	return n;
}

function parseHeading(line: string): { level: number; rawText: string } | null {
	let hashes = 0;
	while (hashes < line.length && hashes < 6 && line[hashes] === '#') {
		hashes += 1;
	}
	if (hashes < 1 || hashes > 4) return null;
	if (line[hashes] !== ' ') return null;
	const rawText = line.slice(hashes + 1).trim();
	if (!rawText) return null;
	return { level: hashes, rawText };
}

function parseUnorderedItem(line: string): { indent: number; text: string } | null {
	const indent = leadingSpaces(line);
	const rest = line.slice(indent);
	if ((rest.startsWith('- ') || rest.startsWith('* ')) && rest.length > 2) {
		return { indent, text: rest.slice(2).trim() };
	}
	return null;
}

function parseOrderedItem(line: string): { indent: number; text: string } | null {
	const indent = leadingSpaces(line);
	const rest = line.slice(indent);
	let digits = 0;
	while (digits < rest.length && digits < 6) {
		const code = rest.charCodeAt(digits);
		if (code >= 48 && code <= 57) digits += 1;
		else break;
	}
	if (digits === 0) return null;
	if (rest[digits] === '.' && rest[digits + 1] === ' ') {
		return { indent, text: rest.slice(digits + 2).trim() };
	}
	return null;
}

function isHorizontalRule(line: string): boolean {
	const trimmed = line.trim();
	if (trimmed.length < 3) return false;
	const marker = trimmed[0];
	if (marker !== '-' && marker !== '*') return false;
	for (let i = 0; i < trimmed.length; i++) {
		if (trimmed[i] !== marker && trimmed[i] !== ' ') return false;
	}
	return true;
}

function splitTableRow(line: string): string[] {
	let trimmed = line.trim();
	if (trimmed.startsWith('|')) trimmed = trimmed.slice(1);
	if (trimmed.endsWith('|')) trimmed = trimmed.slice(0, -1);
	return trimmed.split('|').map((cell) => cell.trim());
}

function isTableSeparator(line: string): boolean {
	const trimmed = line.trim();
	if (!trimmed.includes('-')) return false;
	const cells = splitTableRow(trimmed);
	if (cells.length === 0) return false;
	for (const cell of cells) {
		if (!cell) return false;
		let hasDash = false;
		for (let i = 0; i < cell.length; i++) {
			const ch = cell[i];
			if (ch === '-') hasDash = true;
			else if (ch !== ':' && ch !== ' ') return false;
		}
		if (!hasDash) return false;
	}
	return true;
}

function sanitizeLang(raw: string): string {
	const trimmed = raw.trim().toLowerCase();
	let out = '';
	for (let i = 0; i < trimmed.length && out.length < 24; i++) {
		const code = trimmed.charCodeAt(i);
		const ok =
			(code >= 97 && code <= 122) ||
			(code >= 48 && code <= 57) ||
			trimmed[i] === '-' ||
			trimmed[i] === '+';
		if (ok) out += trimmed[i];
	}
	return out;
}

interface ListEntry {
	text: string;
	subitems: string[];
}

function collectList(
	lines: string[],
	start: number,
	ordered: boolean
): { html: string; nextIndex: number } {
	const entries: ListEntry[] = [];
	let i = start;

	while (i < lines.length) {
		const line = lines[i];
		if (!line.trim()) break;

		const topMatch = ordered ? parseOrderedItem(line) : parseUnorderedItem(line);
		if (topMatch && topMatch.indent < 2) {
			entries.push({ text: topMatch.text, subitems: [] });
			i += 1;
			continue;
		}

		const subMatch = parseUnorderedItem(line);
		if (subMatch && subMatch.indent >= 2 && entries.length > 0) {
			entries[entries.length - 1].subitems.push(subMatch.text);
			i += 1;
			continue;
		}

		if (leadingSpaces(line) >= 2 && entries.length > 0) {
			const current = entries[entries.length - 1];
			const continuation = line.trim();
			if (current.subitems.length > 0) {
				const lastSub = current.subitems.length - 1;
				current.subitems[lastSub] = `${current.subitems[lastSub]} ${continuation}`;
			} else {
				current.text = `${current.text} ${continuation}`;
			}
			i += 1;
			continue;
		}

		break;
	}

	const tag = ordered ? 'ol' : 'ul';
	const itemsHtml = entries
		.map((entry) => {
			const nested =
				entry.subitems.length > 0
					? `<ul>${entry.subitems.map((sub) => `<li>${renderInline(sub)}</li>`).join('')}</ul>`
					: '';
			return `<li>${renderInline(entry.text)}${nested}</li>`;
		})
		.join('');

	return { html: `<${tag}>${itemsHtml}</${tag}>`, nextIndex: i };
}

export function renderMarkdown(md: string): RenderedMarkdown {
	const normalized = md.replace(/\r\n/g, '\n').replace(/\r/g, '\n');
	const lines = normalized.split('\n');
	const blocks: string[] = [];
	const headings: MarkdownHeading[] = [];
	const seenIds = new Map<string, number>();

	let i = 0;
	while (i < lines.length) {
		const line = lines[i];
		const trimmed = line.trim();

		if (!trimmed) {
			i += 1;
			continue;
		}

		if (trimmed.startsWith('```')) {
			const lang = sanitizeLang(trimmed.slice(3));
			const codeLines: string[] = [];
			i += 1;
			while (i < lines.length && !lines[i].trim().startsWith('```')) {
				codeLines.push(lines[i]);
				i += 1;
			}
			if (i < lines.length && lines[i].trim().startsWith('```')) {
				i += 1;
			}
			const langAttr = lang ? ` data-lang="${lang}"` : '';
			blocks.push(`<pre${langAttr}><code>${escapeHtml(codeLines.join('\n'))}</code></pre>`);
			continue;
		}

		const heading = parseHeading(trimmed);
		if (heading) {
			const plainText = stripInlineSyntax(heading.rawText);
			const id = slugifyHeading(plainText, seenIds);
			const tagLevel = heading.level === 1 ? 2 : heading.level;
			if (tagLevel === 2 || tagLevel === 3) {
				headings.push({ id, text: plainText, level: tagLevel });
			}
			blocks.push(
				`<h${tagLevel} id="${escapeHtml(id)}">${renderInline(heading.rawText)}</h${tagLevel}>`
			);
			i += 1;
			continue;
		}

		if (isHorizontalRule(line)) {
			blocks.push('<hr />');
			i += 1;
			continue;
		}

		if (
			line.includes('|') &&
			i + 1 < lines.length &&
			isTableSeparator(lines[i + 1])
		) {
			const headers = splitTableRow(line);
			i += 2;
			const bodyRows: string[][] = [];
			while (i < lines.length && lines[i].trim() && lines[i].includes('|')) {
				bodyRows.push(splitTableRow(lines[i]));
				i += 1;
			}
			const thead = `<thead><tr>${headers
				.map((cell) => `<th>${renderInline(cell)}</th>`)
				.join('')}</tr></thead>`;
			const tbody =
				bodyRows.length > 0
					? `<tbody>${bodyRows
							.map(
								(row) =>
									`<tr>${headers
										.map((_, idx) => `<td>${renderInline(row[idx] ?? '')}</td>`)
										.join('')}</tr>`
							)
							.join('')}</tbody>`
					: '';
			blocks.push(`<div class="md-table-wrap"><table>${thead}${tbody}</table></div>`);
			continue;
		}

		if (trimmed.startsWith('>')) {
			const quoteLines: string[] = [];
			while (i < lines.length && lines[i].trim().startsWith('>')) {
				const content = lines[i].trim().slice(1).trim();
				quoteLines.push(content);
				i += 1;
			}
			blocks.push(`<blockquote><p>${renderInline(quoteLines.join(' '))}</p></blockquote>`);
			continue;
		}

		if (parseUnorderedItem(line)) {
			const list = collectList(lines, i, false);
			blocks.push(list.html);
			i = list.nextIndex;
			continue;
		}

		if (parseOrderedItem(line)) {
			const list = collectList(lines, i, true);
			blocks.push(list.html);
			i = list.nextIndex;
			continue;
		}

		const paraLines: string[] = [];
		while (i < lines.length) {
			const next = lines[i];
			const nextTrimmed = next.trim();
			if (!nextTrimmed) break;
			if (
				nextTrimmed.startsWith('```') ||
				nextTrimmed.startsWith('>') ||
				parseHeading(nextTrimmed) ||
				parseUnorderedItem(next) ||
				parseOrderedItem(next) ||
				isHorizontalRule(next) ||
				(next.includes('|') && i + 1 < lines.length && isTableSeparator(lines[i + 1]))
			) {
				break;
			}
			paraLines.push(nextTrimmed);
			i += 1;
		}
		if (paraLines.length > 0) {
			blocks.push(`<p>${renderInline(paraLines.join(' '))}</p>`);
		} else {
			i += 1;
		}
	}

	return { html: blocks.join('\n'), headings };
}

import { $, api, el, icon, tag, jobHeading, link, skillName, emptyState, loading, notice, busy, warningText, openDialog, toast, placePicker } from './ui.js?v=20261209-5';
import { savedCredential, time, date, number, skillLabel, experienceLine, percent, ROLE_QUERIES } from './logic.mjs?v=20261209-5';

const SESSION_KEY = 'careerlens.cv.v1';
export function initCV(context) {
  let credentials = null, profile = null, uploading = false, matching = null, role = null, shownMatches = 0;
  function remember(value) { try { if (value) sessionStorage.setItem(SESSION_KEY, JSON.stringify(value)); else sessionStorage.removeItem(SESSION_KEY); } catch {} }
  function wipe(message = '') {
    matching?.abort(); matching = null;
    credentials = null; profile = null; role = null; remember(null);
    $('cv-active').hidden = true; $('cv-empty').hidden = false;
    $('cv-skills').replaceChildren(); $('cv-pages').replaceChildren(); $('cv-expiry').textContent = '';
    $('cv-insights').replaceChildren(); $('cv-insights').hidden = true;
    $('cv-match-results').replaceChildren(emptyState('Hồ sơ đã sẵn sàng.', 'Chọn “Đối chiếu” để tìm việc làm liên quan đến CV.', 'scan'));
    $('cv-match-results').setAttribute('aria-busy', 'false');
    $('match-form').reset(); $('cv-file').value = '';
    busy($('match-submit'), false, 'Đối chiếu');
    notice($('cv-message'), message, message ? 'warning' : '');
  }
  function expiry() {
    if (!credentials) return false;
    const remaining = Date.parse(credentials.expires_at) - Date.now();
    if (remaining <= 0) { wipe('Phiên CV đã hết hạn. Hãy tải lại hồ sơ để tiếp tục.'); return true; }
    $('cv-expiry').textContent = `Tự xóa lúc ${time(credentials.expires_at)} (${remaining < 60000 ? 'còn dưới 1 phút' : `còn ${Math.ceil(remaining / 60000)} phút`})`;
    $('cv-expiry').title = `Hết hạn ${time(credentials.expires_at)} ngày ${date(credentials.expires_at)}`;
    return false;
  }
  function authorization(value = credentials) { return { Authorization: `Bearer ${value.token}` }; }
  function showProfile(data) {
    profile = data.profile;
    credentials = { ...credentials, id: data.id, expires_at: data.expires_at };
    remember(credentials);
    $('cv-empty').hidden = true; $('cv-active').hidden = false;
    $('cv-page-count').textContent = `${number(profile.pages.length)} trang đã đọc`;
    $('cv-skill-count').textContent = number(profile.skills.length);
    $('cv-skills').replaceChildren(...(profile.skills.length ? profile.skills.map(skill => {
      const detail = el('details', { class: 'cv-skill' }, el('summary', {}, skill.name, el('span', { text: `${skill.evidence.length} đoạn trích` })));
      for (const span of skill.evidence) {
        const page = profile.pages.find(item => item.number === span.page);
        detail.append(el('p', { class: 'evidence-label', text: `Trang ${span.page}` }));
        if (page) detail.append(el('blockquote', { class: 'evidence-block' }, page.text.slice(Math.max(0, span.start - 55), span.start), el('mark', { text: span.text }), page.text.slice(span.end, Math.min(page.text.length, span.end + 55))));
      }
      return detail;
    }) : [el('p', { class: 'report-note', text: 'Chưa tìm thấy kỹ năng trong CV. Hãy kiểm tra văn bản đã đọc hoặc nhập vị trí bạn muốn tìm.' })]));
    $('cv-pages').replaceChildren(...profile.pages.map(page => el('section', {}, el('h3', { class: 'cv-page-label', text: `TRANG ${page.number}` }), el('pre', { class: 'cv-page-text', text: page.text || 'Trang này chưa có văn bản được đọc.' }))), el('p', { class: 'report-note', text: warningText(profile.warnings) }));
    expiry();
  }
  const nameOf = slug => profile?.skills.find(item => item.slug === slug)?.name || skillName(slug, context.overview());
  function markRole() { for (const chip of document.querySelectorAll('.role-chip')) chip.setAttribute('aria-pressed', String(chip.dataset.role === role)); }
  function renderInsights(data) {
    const host = $('cv-insights');
    const { experience, skill_groups: groups } = data.summary;
    const source = experience ? `Ước đoán từ: “${experience.evidence}”${experience.basis === 'date_ranges' ? ' (mốc thời gian làm việc)' : ''}` : 'CV không nêu số năm hoặc mốc thời gian làm việc';
    const row = (label, title, ...content) => el('div', { class: 'insights-row' }, el('dt', { text: label }), el('dd', { title }, ...content));
    const rows = el('dl', { class: 'insights-rows' },
      row('Kinh nghiệm', source, el('strong', { text: experienceLine(experience) }), experience ? el('span', { class: 'muted', text: ' (ước đoán)' }) : null),
      ...groups.map(group => {
        const names = group.skills.map(nameOf), shown = names.slice(0, 8);
        return row(group.label, names.join(', '), ...shown.map(name => tag(name)), names.length > shown.length ? el('span', { class: 'muted', text: `+${names.length - shown.length}` }) : null);
      }));
    const roles = data.roles.length
      ? el('div', { class: 'insights-roles' }, ...data.roles.map(item => {
        const gaps = item.common_gaps.map(nameOf).join(', ');
        return el('button', { class: 'role-chip', type: 'button', 'data-role': item.key, 'aria-pressed': 'false', title: `Đối chiếu CV với các tin ${item.label}`, onclick: () => { $('target-role').value = ROLE_QUERIES[item.key] || item.label; role = item.key; markRole(); match(); } },
          el('span', { class: 'role-top' }, el('strong', {}, item.label, item.stated_in_cv ? el('span', { class: 'role-stated', title: 'Vị trí này được ghi trong CV nên luôn đứng đầu', text: 'Theo CV' }) : null), el('span', { class: 'role-fit', text: `khớp ${percent(item.fit)}` })),
          el('span', { class: 'role-meta', text: `${number(item.matching_listings)} tin liên quan${gaps ? ` · hay thiếu: ${gaps}` : ''}` }));
      }))
      : el('p', { class: 'cv-hint', text: 'Chưa có vị trí nào khớp đủ với kỹ năng trong CV. Bạn vẫn có thể nhập vị trí muốn tìm bên dưới.' });
    host.replaceChildren(rows, el('div', {}, el('h3', { class: 'insights-subtitle', text: 'Vị trí phù hợp' }), roles,
      data.roles.length ? el('p', { class: 'cv-hint', text: `Bấm một vị trí để đối chiếu. Mức khớp so kỹ năng với ${number(data.eligible_listings)} tin hiện có, không phải khả năng được tuyển.` }) : null));
    markRole();
    host.hidden = false;
  }
  async function loadInsights() {
    const current = credentials && { ...credentials };
    if (!current || !profile) return;
    $('cv-insights').hidden = false; $('cv-insights').replaceChildren(loading('Đang tóm tắt CV…'));
    try {
      const data = await api(`/cv/${current.id}/insights`, { method: 'POST', headers: authorization(current), json: {} });
      if (credentials?.id === current.id) renderInsights(data);
    } catch (error) {
      if (credentials?.id === current.id) $('cv-insights').replaceChildren(el('p', { class: 'report-note', text: `Chưa tóm tắt được CV. ${error.message}` }));
    }
  }
  // The source line around a mention, with the mention highlighted.
  function quote(label, context, term) {
    const at = context ? context.toLowerCase().indexOf(term.toLowerCase()) : -1;
    return el('p', { class: 'cv-quote' }, el('span', { class: 'cv-quote-label', text: label }), at < 0
      ? el('span', { text: context || `“${term}”` })
      : el('span', {}, context.slice(0, at), el('mark', { text: context.slice(at, at + term.length) }), context.slice(at + term.length)));
  }
  function cvContext(skill) {
    const span = skill.cv_evidence[0], page = profile?.pages.find(item => item.number === span.page);
    if (!page) return '';
    const line = [page.text.lastIndexOf('\n', span.start - 1) + 1, page.text.indexOf('\n', span.end)];
    const start = Math.max(line[0], span.start - 90), end = Math.min(line[1] < 0 ? page.text.length : line[1], span.end + 90);
    return `${start > line[0] ? '…' : ''}${page.text.slice(start, end).replace(/\s+/g, ' ').trim()}${end < (line[1] < 0 ? page.text.length : line[1]) ? '…' : ''}`;
  }
  function fitTone(fit) { return fit >= 0.7 ? 'high' : fit >= 0.5 ? 'mid' : 'low'; }
  function matchCard(job) {
    const shared = job.matched_skills.length, total = shared + job.skills_not_seen_in_cv.length;
    const heading = jobHeading(job, context.openJob);
    heading.querySelector('.job-card-tools').prepend(el('span', { class: `cv-score ${fitTone(job.fit)}`, title: 'Mức khớp: tỉ lệ kỹ năng của tin có trong CV, cân với số kỹ năng CV được dùng. Không phải khả năng được tuyển.', text: total ? `khớp ${percent(job.fit)}` : 'Chưa rõ kỹ năng' }));
    const name = slug => skillName(slug, context.overview());
    const line = (label, tags) => tags.length ? el('div', { class: 'cv-skill-line' }, el('span', { class: 'cv-skill-label', text: label }), ...tags) : null;
    const compare = el('div', { class: 'cv-compare' },
      line(`Có trong CV · ${shared}/${total}`, job.matched_skills.map(skill => tag(name(skill.slug), 'green'))),
      line('CV chưa có', job.skills_not_seen_in_cv.map(skill => tag(skillLabel(name(skill.slug), skill.requirement), skill.requirement === 'required' ? 'amber' : ''))));
    const details = el('details', { class: 'comparison-detail' }, el('summary', {}, 'Xem câu trích từ CV và tin', icon('chevron-down')));
    for (const skill of job.matched_skills) details.append(el('div', { class: 'cv-quote-group' }, el('h4', { text: name(skill.slug) }), quote('CV', cvContext(skill), skill.cv_evidence[0].text), quote('Tin', skill.job_evidence.context, skill.job_evidence.text)));
    if (job.skills_not_seen_in_cv.length) details.append(el('h4', { class: 'cv-quote-heading', text: 'Tin có nhắc, CV chưa có' }), ...job.skills_not_seen_in_cv.map(skill => el('div', { class: 'cv-quote-group' }, el('h4', { text: skillLabel(name(skill.slug), skill.requirement) }), quote('Tin', skill.job_evidence.context, skill.job_evidence.text))));
    if (job.cv_skills_not_mentioned_in_job.length) details.append(el('h4', { class: 'cv-quote-heading', text: 'Có trong CV, tin không nhắc' }), el('p', { class: 'report-note', text: job.cv_skills_not_mentioned_in_job.map(name).join(', ') }));
    return el('article', { class: 'cv-panel cv-match' }, heading, compare, el('div', { class: 'cv-match-foot' },
      total || job.cv_skills_not_mentioned_in_job.length ? details : el('span'),
      el('div', { class: 'cv-match-actions' }, context.saveButton(job), link(job.source_url, 'Tin gốc'), el('button', { class: 'text-button', type: 'button', onclick: () => context.openJob(job.job_id) }, 'Xem chi tiết', icon('arrow-right')))));
  }
  async function match(more = false) {
    if (!credentials || expiry()) return;
    const target = $('target-role').value.trim();
    if (target && target.length < 2) { $('target-role').reportValidity(); return; }
    matching?.abort(); const current = new AbortController(); matching = current;
    const currentCredentials = { ...credentials };
    const json = { top_k: 5, offset: more ? shownMatches : 0, filters: {} };
    if (target) json.target_role = target;
    if (role) json.role = role;
    if ($('cv-location').value.trim()) json.filters.location = $('cv-location').value.trim();
    if ($('cv-country').value) json.filters.country = $('cv-country').value;
    const results = $('cv-match-results'), moreButton = results.querySelector('.cv-more');
    if (more) busy(moreButton, true, 'Đang tải');
    else { busy($('match-submit'), true, 'Đang đối chiếu'); results.setAttribute('aria-busy', 'true'); results.replaceChildren(loading('Đang tìm việc làm liên quan đến CV…')); }
    try {
      const report = await api(`/cv/${currentCredentials.id}/matches`, { method: 'POST', headers: authorization(currentCredentials), signal: current.signal, json });
      if (matching !== current || credentials?.id !== currentCredentials.id || expiry()) return;
      const cards = report.items.map(matchCard);
      if (more) { moreButton.remove(); results.querySelector('.cv-match-end')?.before(...cards); }
      else {
        shownMatches = 0;
        const header = el('h2', { class: 'match-result-heading' }, 'Việc làm liên quan đến CV ', el('span', { class: 'count-pill', text: number(report.total_matches) }));
        const note = el('p', { class: 'cv-hint', text: `${json.target_role && !json.role ? 'Xếp theo mức khớp kỹ năng và độ liên quan tới vị trí bạn nhập' : 'Xếp theo mức khớp kỹ năng'}, so với ${number(report.unique_documents)} việc làm. Mức “bắt buộc/ưu tiên” lấy từ câu chữ trong tin; kỹ năng không ghi mức là tin không nói rõ.` });
        const warning = warningText(report.warnings.filter(code => !['literal_mentions_not_verified_proficiency_or_negation', 'pdf_reading_order_may_differ_from_visual_layout', 'requirement_levels_from_wording_cues_unspecified_means_no_cue'].includes(code)));
        results.replaceChildren(header, note, ...(cards.length ? cards : [emptyState('Chưa tìm thấy việc làm liên quan', 'Thử một vị trí khác, bỏ bộ lọc địa điểm hoặc quốc gia, hoặc kiểm tra kỹ năng/văn bản đã đọc.', 'scan')]), el('p', { class: 'report-note cv-match-end', text: warning }));
      }
      shownMatches = report.offset + report.items.length;
      if (shownMatches < report.total_matches) results.querySelector('.cv-match-end').before(el('button', { class: 'button secondary cv-more', type: 'button', onclick: () => match(true) }, `Xem thêm việc làm (${number(shownMatches)}/${number(report.total_matches)})`));
      if (more) cards[0]?.querySelector('.job-title')?.focus();
    } catch (error) {
      if (error.name === 'AbortError' || matching !== current) return;
      if (error.status === 404) wipe('Phiên CV đã hết hạn hoặc không còn truy cập được. Hãy tải lại CV.');
      else if (more) { busy(moreButton, false, 'Xem thêm việc làm'); toast(`Chưa tải thêm được. ${error.message}`); }
      else results.replaceChildren(emptyState('Chưa thể đối chiếu CV.', error.message, 'info', el('button', { class: 'button secondary', onclick: () => match(), text: 'Thử lại' })));
    } finally { if (matching === current) { busy($('match-submit'), false, 'Đối chiếu'); results.setAttribute('aria-busy', 'false'); } }
  }
  async function upload(file) {
    if (!file || uploading || credentials) return;
    const max = context.overview()?.cv_max_bytes || 2 * 1024 * 1024;
    if (file.size > max) { notice($('cv-message'), 'File vượt giới hạn 2 MiB. Hãy xuất lại CV gọn hơn.', 'error'); return; }
    if (!/\.pdf$/i.test(file.name) && file.type !== 'application/pdf') { notice($('cv-message'), 'Hãy chọn một file PDF có văn bản.', 'error'); return; }
    uploading = true; $('cv-file').disabled = true; $('drop-zone').setAttribute('aria-busy', 'true');
    notice($('cv-message'), 'Đang đọc văn bản và nhận diện kỹ năng trong CV…');
    try {
      const data = await api('/cv', { method: 'POST', headers: { 'Content-Type': 'application/pdf' }, body: file });
      credentials = { id: data.id, token: data.access_token, expires_at: data.expires_at };
      showProfile(data); notice($('cv-message'), ''); toast('Đã đọc CV. Bạn có thể mở từng kỹ năng để xem đoạn trích.');
      // One after the other: the server runs only two CV computations at a time.
      await loadInsights();
      if (profile?.skills.length) await match();
    } catch (error) { notice($('cv-message'), error.message, 'error'); }
    finally { uploading = false; $('cv-file').disabled = false; $('drop-zone').setAttribute('aria-busy', 'false'); $('cv-file').value = ''; }
  }
  $('cv-file').addEventListener('change', event => upload(event.target.files?.[0]));
  for (const event of ['dragenter', 'dragover']) $('drop-zone').addEventListener(event, event => { event.preventDefault(); if (!uploading) $('drop-zone').classList.add('dragging'); });
  for (const event of ['dragleave', 'drop']) $('drop-zone').addEventListener(event, event => { event.preventDefault(); $('drop-zone').classList.remove('dragging'); });
  $('drop-zone').addEventListener('drop', event => { if (event.dataTransfer.files.length > 1) notice($('cv-message'), 'Hãy chọn một CV mỗi lần.', 'warning'); else upload(event.dataTransfer.files[0]); });
  // Typing a role replaces the suggested family.
  $('target-role').addEventListener('input', () => { role = null; markRole(); });
  placePicker($('cv-location'), () => match());
  $('cv-country').addEventListener('change', () => match());
  $('match-form').addEventListener('submit', event => { event.preventDefault(); match(); });
  $('delete-cv').addEventListener('click', () => { if (credentials && !expiry()) openDialog('delete-dialog'); });
  $('confirm-delete-cv').addEventListener('click', async () => {
    if (!credentials) { $('delete-dialog').close(); return; }
    const current = { ...credentials }; matching?.abort(); matching = null;
    busy($('confirm-delete-cv'), true, 'Đang xóa'); $('match-submit').disabled = true;
    try { await api(`/cv/${current.id}`, { method: 'DELETE', headers: authorization(current) }); wipe(); $('delete-dialog').close(); toast('Đã xóa hồ sơ CV khỏi hệ thống đang chạy.'); }
    catch (error) { if (error.status === 404) { wipe(); $('delete-dialog').close(); toast('Hồ sơ không còn truy cập được.'); } else { $('delete-dialog').close(); notice($('cv-message'), `Chưa xóa được CV. ${error.message}`, 'error'); } }
    finally { busy($('confirm-delete-cv'), false, 'Xóa hồ sơ'); $('match-submit').disabled = false; }
  });
  setInterval(expiry, 1000);
  (async () => {
    let stored; try { stored = savedCredential(sessionStorage.getItem(SESSION_KEY)); } catch {}
    if (!stored) { remember(null); return; }
    credentials = stored; uploading = true; $('cv-file').disabled = true;
    notice($('cv-message'), 'Đang khôi phục phiên CV trong tab này…');
    try { showProfile(await api(`/cv/${stored.id}`, { headers: authorization(stored) })); notice($('cv-message'), ''); loadInsights(); }
    catch (error) { if (error.status === 404) wipe('Phiên CV trước đã hết hạn hoặc đã bị xóa.'); else { wipe(); remember(stored); notice($('cv-message'), 'Chưa khôi phục được hồ sơ. Phiên cũ vẫn được giữ trong tab; hãy thử tải lại trang khi máy chủ sẵn sàng.', 'error'); } }
    finally { uploading = false; $('cv-file').disabled = false; }
  })();
}

import test from 'node:test';
import assert from 'node:assert/strict';
import { safeUrl, savedCredential, initials, duration, sourceName, descriptionText, descriptionSegments, skillLabel, requirementName, credentialProblem, statusCounts, statusName, APPLICATION_STATUSES, matchKind, onlySemantic, usernameProblem, loginProblem, normalizeUsername, isHeadingLine } from '../../app/web/static/logic.mjs';

test('source links allow only credential-free HTTP(S), including hostile schemes', () => {
  for (const url of ['javascript:alert(1)', 'data:text/html,<script>x</script>', 'file:///etc/passwd', '//evil.test', 'https://user:secret@example.com', 'not a url']) assert.equal(safeUrl(url), null);
  assert.equal(safeUrl('https://example.com/jobs?q=python'), 'https://example.com/jobs?q=python');
});
test('CV credentials are bounded, expiring and limited to the three required fields', () => {
  const value = { id: 'ab123456-1234-1234-1234-abcdef123456', token: 'A'.repeat(43), expires_at: '2030-01-01T12:00:00Z', profile: 'must not persist' };
  const now = Date.parse('2030-01-01T11:59:00Z');
  assert.deepEqual(Object.keys(savedCredential(JSON.stringify(value), now)), ['id', 'token', 'expires_at']);
  assert.equal(savedCredential(JSON.stringify(value), Date.parse('2030-01-01T12:00:00Z')), null);
  for (const update of [{ token: 'bad token' }, { id: '../secret' }, { expires_at: 'not-a-date' }]) assert.equal(savedCredential(JSON.stringify({ ...value, ...update }), now), null);
  assert.equal(savedCredential('{invalid}', now), null);
});
test('labels preserve actual source names and do not imply a user account', () => {
  assert.equal(initials('Ericsson AB'), 'EA');
  assert.equal(sourceName('jobtech'), 'JobTech');
  assert.equal(sourceName('unknown-source'), 'unknown-source');
  assert.equal(duration(3600), '1 giờ');
  assert.equal(duration(90), '2 phút');
});

test('description line breaks render as newlines without interpreting other markup', () => {
  assert.equal(descriptionText('A<br>B<BR />C<br/>D'), 'A\nB\nC\nD');
  assert.equal(descriptionText('<script>alert(1)</script><br>React'), '<script>alert(1)</script>\nReact');
  assert.equal(descriptionText('Giữ nguyên <bravo> và C++'), 'Giữ nguyên <bravo> và C++');
});

test('description highlights section labels without changing source text or treating bullets as headings', () => {
  const input = 'Yêu cầu công việc:\n• Biết Python\nResponsibilities: Design APIs.\nVi söker dig som har erfarenhet.\nKvalifikationer\nKrav: <script>x</script>';
  const parts = descriptionSegments(input);
  assert.equal(parts.map(part => part.text).join(''), input);
  assert.deepEqual(parts.filter(part => part.heading).map(part => part.text), ['Yêu cầu công việc:', 'Responsibilities:', 'Kvalifikationer', 'Krav:']);
  assert.equal(descriptionSegments('Yêu cầu Python và SQL').some(part => part.heading), false);
  assert.deepEqual(descriptionSegments('Benefits<br>Health care').filter(part => part.heading).map(part => part.text), ['Benefits']);
});

test('recognizes the actual Arm job section titles', () => {
  const input = 'What you might be working on as a Graduate?\nBody\nWe are looking for individuals who:\nQualifications\nQualities that will help your application stand out:\nAdditional Information:\nIn Return:';
  assert.deepEqual(descriptionSegments(input).filter(part => part.heading).map(part => part.text), [
    'What you might be working on as a Graduate?', 'We are looking for individuals who:',
    'Qualifications', 'Qualities that will help your application stand out:', 'Additional Information:', 'In Return:'
  ]);
});

test('recognizes job headings in the IKEA posting and common alternatives without bolding prose', () => {
  const text = 'About this work area\nWe build a platform.\nYour responsibilities\nWho you are\n- You have 5+ years of experience.\nWhat you will bring:\nOm jobbet\nQuyền lợi đối với ứng viên';
  const parts = descriptionSegments(text);
  assert.equal(parts.map(part => part.text).join(''), text);
  assert.deepEqual(parts.filter(part => part.heading).map(part => part.text), [
    'About this work area', 'Your responsibilities', 'Who you are', 'What you will bring:', 'Om jobbet', 'Quyền lợi đối với ứng viên'
  ]);
  assert.equal(descriptionSegments('Who you are matters to our team.').some(part => part.heading), false);
  assert.equal(descriptionSegments('- Who you are: experienced engineer').some(part => part.heading), false);
});

test('question completion matches prefixes without requiring Vietnamese accents', async () => {
  const { questionCompletion } = await import('../../app/web/static/logic.mjs');
  const options = ['Có bao nhiêu tin nhắc đến Python?', 'Tìm việc Python'];
  assert.equal(questionCompletion('co bao', options), options[0]);
  assert.equal(questionCompletion('TÌM', options), options[1]);
  assert.equal(questionCompletion('', options), null);
  assert.equal(questionCompletion(options[0], options), null);
  assert.equal(questionCompletion('không liên quan', options), null);
  assert.equal(questionCompletion('Có\nbao', options), null);
});

test('requirement labels only annotate explicit levels', () => {
  assert.equal(skillLabel('Python', 'required'), 'Python · bắt buộc');
  assert.equal(skillLabel('React', 'preferred'), 'React · ưu tiên');
  assert.equal(skillLabel('Docker', 'unspecified'), 'Docker');
  assert.equal(requirementName('anything-else'), '');
});
test('account form checks email shape and password length before sending', () => {
  assert.equal(credentialProblem('ana@example.com', '12345678'), null);
  for (const email of ['ana', 'ana@example', 'a b@example.com', '@example.com', 'ana@@example.com']) assert.match(credentialProblem(email, '12345678'), /email/);
  assert.match(credentialProblem('ana@example.com', '1234567'), /8 ký tự/);
  assert.match(credentialProblem('ana@example.com', 'x'.repeat(129)), /128/);
});

test('application status helpers count known states and label them', () => {
  assert.deepEqual(APPLICATION_STATUSES.map(([key]) => key), ['saved', 'applied', 'interviewing', 'offer', 'rejected']);
  assert.deepEqual(statusCounts([{ status: 'applied' }, { status: 'applied' }, { status: 'offer' }, { status: 'bogus' }]), { saved: 0, applied: 2, interviewing: 0, offer: 1, rejected: 0 });
  assert.equal(statusName('interviewing'), 'Phỏng vấn');
  assert.equal(statusName('unknown'), 'Đã lưu');
});

test('match kind separates keyword hits from nearest-neighbour-only hits', () => {
  assert.equal(matchKind({ bm25_score: 3.2 }), 'keyword');
  assert.equal(matchKind({ bm25_score: null }), 'semantic');
  assert.equal(matchKind({ title: 'browse item' }), null);
  assert.equal(onlySemantic([{ bm25_score: null }, { bm25_score: null }]), true);
  assert.equal(onlySemantic([{ bm25_score: null }, { bm25_score: 0.4 }]), false);
  assert.equal(onlySemantic([]), false);
});

test('username and login validation mirror the API rules', () => {
  assert.equal(normalizeUsername('  Ana.Nguyen '), 'ana.nguyen');
  for (const good of ['ana', 'Ana_2', 'a.b.c', 'x'.repeat(30)]) assert.equal(usernameProblem(good), null);
  assert.match(usernameProblem('ab'), /3–30/);
  assert.match(usernameProblem('x'.repeat(31)), /3–30/);
  for (const bad of ['_ana', 'ana.', 'an a', 'ana@x', 'ánh']) assert.match(usernameProblem(bad), /chữ thường/);
  assert.equal(loginProblem('ana', '12345678'), null);
  assert.equal(loginProblem('ana@example.com', '12345678'), null);
  assert.match(loginProblem('a', '12345678'), /email hoặc tên người dùng/);
  assert.match(loginProblem('ana', 'short'), /8 ký tự/);
});

test('section titles are recognised by known phrase, trailing colon or capitals', () => {
  for (const title of ['Om uppdraget', 'Vi söker dig som har:', 'What you’ll do', 'Nice to have', 'Mô tả công việc', 'YÊU CẦU', 'JOB REQUIREMENTS', 'Du kommer bland annat att:', 'Tại sao bạn sẽ yêu thích làm việc tại đây', 'Om Randstad', 'About GreenNode', 'Vad vi erbjuder']) assert.equal(isHeadingLine(title), true, title);
  for (const text of ['Who you are matters to our team.', 'Yêu cầu Python và SQL', 'Omfattning: Heltid', 'Hemsida – https://example.se/', '- Python:', 'We build things. Then we ship:', 'AWS', 'A'.repeat(80) + ':', 'Om du har frågor', 'About you and me'.replace('you and me', 'the role and team today')]) assert.equal(isHeadingLine(text), false, text);
  const bold = descriptionSegments('Om uppdraget\nDu kommer att koda.\nVi erbjuder\nFriskvård').filter(part => part.heading).map(part => part.text);
  assert.deepEqual(bold, ['Om uppdraget', 'Vi erbjuder']);
});

test('translation progress is an estimate that never claims completion', async () => {
  const { translationEstimateMs, translationProgress } = await import('../../app/web/static/logic.mjs');
  assert.equal(translationEstimateMs(0), 5000);
  assert.equal(translationEstimateMs(8208), 35832);
  assert.equal(translationEstimateMs(10_000_000), 240000);
  const estimate = 20000;
  assert.equal(translationProgress(0, estimate), 0);
  assert.equal(translationProgress(-5, estimate), 0);
  assert.equal(translationProgress(10000, estimate), 45);
  assert.equal(translationProgress(20000, estimate), 90);
  const late = [30000, 60000, 600000].map(ms => translationProgress(ms, estimate));
  assert.deepEqual(late, [...late].sort((a, b) => a - b));
  assert.ok(late.every(value => value >= 90 && value <= 99));
});

import { deadlineState, levelText, localDate } from '../../app/web/static/logic.mjs';

test('deadlines expire only after their day and unknown dates never count as expired', () => {
  assert.equal(deadlineState('2026-11-24', '2026-11-25'), 'expired');
  assert.equal(deadlineState('2026-11-25', '2026-11-25'), 'soon');
  assert.equal(deadlineState('2026-12-02', '2026-11-25'), 'soon');
  assert.equal(deadlineState('2026-12-03', '2026-11-25'), 'open');
  assert.equal(deadlineState(null, '2026-11-25'), null);
  assert.equal(deadlineState('soon', '2026-11-25'), null);
  assert.equal(localDate(new Date(2026, 0, 5, 23, 59)), '2026-01-05');
});

test('level text shows only stated seniority and experience', () => {
  assert.equal(levelText({ seniority: 'senior', experience_years_min: 5 }), 'Senior · Từ 5 năm kinh nghiệm');
  assert.equal(levelText({ seniority: 'unknown', experience_years_min: 0 }), 'Không yêu cầu kinh nghiệm');
  assert.equal(levelText({ seniority: 'unknown', experience_years_min: null }), '');
  assert.equal(levelText(null), '');
});

test('CV insights helpers keep the summary to one line each', async () => {
  const { experienceLine, compactList, percent } = await import('../../app/web/static/logic.mjs');
  assert.equal(experienceLine(null), 'Chưa xác định số năm kinh nghiệm');
  assert.equal(experienceLine({ years: 3, level: 'mid' }), '~3 năm kinh nghiệm · Middle');
  assert.equal(experienceLine({ years: 0, level: 'intern' }), 'Dưới 1 năm kinh nghiệm · Thực tập / Fresher');
  assert.deepEqual(compactList(['a', 'b', 'c'], 2), { shown: 'a · b', more: 1, all: 'a, b, c' });
  assert.equal(percent(0.746), '75%');
});

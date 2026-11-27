import {calibrationCaption, empty, modeOptions, plotHeader, probeOptions, status} from '../components/common.js';
import {directions, modes, releaseDay} from '../constants.js';
import {clock, escape, minute, round} from '../utils/format.js';
import {formData, handle, inlineError} from '../utils/form.js';
import {api, notify, profile} from '../store.js';

const signed = value => `${value > 0 ? '+' : ''}${round(value)}`;

function alertCard(row, probes, canConfirm) {
  const probe = probes.find(item => item.id === row.probe_id);
  return `<article class="drift-alert" data-direction="${escape(row.direction)}">
    <header><div><h3>${escape(probe?.code)} · ${escape(row.day)} · ${escape(modes[row.mode])}
      <small>${escape(row.version)}</small></h3>
      <p>${clock(row.first_minute)}–${clock(row.last_minute)} 连续 ${row.pair_count} 笔
      ${escape(directions[row.direction])}，最大偏差 <strong>${round(row.max_abs_deviation)} lx</strong></p></div>
      ${status(row.status)}</header>
    <table><thead><tr><th>测量分钟</th><th>探头 lx</th><th>换算 lx</th><th>基准 lx</th><th>偏差</th></tr></thead>
    <tbody>${row.evidence.map(pair => `<tr><td>${clock(pair.minute)}</td><td>${round(pair.raw_lux)}</td>
      <td>${round(pair.adjusted_lux)}</td><td>${round(pair.reference_lux)}</td>
      <td>${signed(pair.deviation)}</td></tr>`).join('')}</tbody></table>
    ${row.confirmation ? `<blockquote>班长 ${escape(row.confirmation.confirmed_by)} 于 ${escape(row.confirmation.confirmed_at?.replace('T', ' '))} 确认${row.confirmation.note ? `：${escape(row.confirmation.note)}` : ''}</blockquote>` : ''}
    ${canConfirm && row.status === 'pending' ? `<form data-confirm="${escape(row.evidence_digest)}" data-probe="${row.probe_id}">
      <label>确认说明<input name="note" minlength="4" placeholder="核对基准表和探头遮挡"></label>
      <button type="submit">班长确认这次漂移</button>${inlineError}</form>` : ''}
  </article>`;
}

export async function showReadings(root, context) {
  const [probes, active, readings, drift] = await Promise.all(
    [api().probes(), api().active(), api().readings(), api().drift()]);
  const role = profile().role;
  const canCapture = role !== 'viewer';
  const canConfirm = role === 'supervisor';
  const probeName = id => probes.find(p => p.id === id)?.code || '—';
  root.innerHTML = `${plotHeader('值班用表', '早班交接', '记录经签发的补光读数；巡检基准读数晚到补录后，在同一页面对出偏差。')}
    <div class="desk">
    <section>
      <div class="active-strip"><h2>现行换算单</h2>${active.map(row => `<p><a href="#calibrations?version=${row.id}">
        ${escape(row.version)}</a> · ${escape(row.release_day)} · ${escape(modes[row.mode])} · ${escape(calibrationCaption(row, probes))} ${status(row.state)}</p>`).join('') || empty('当前未签发任何时段。')}</div>

      <h2>巡检偏差</h2>
      ${drift.alerts.map(row => alertCard(row, probes, canConfirm)).join('') ||
        empty('暂无连续三笔同向超限偏差。巡检基准读数补录后会自动重排。')}

      <details class="drift-ledger" ${drift.alerts.length ? '' : 'open'}><summary>逐笔配对 · ${drift.pairs.length} 笔</summary>
      <div class="scroll-table"><table><caption>凭证与基准读数配对</caption>
      <thead><tr><th>测量分钟</th><th>探头</th><th>档位</th><th>换算 lx</th><th>基准 lx</th><th>偏差</th><th>状态</th></tr></thead>
      <tbody>${drift.pairs.map(row => `<tr><td>${escape(row.day)} ${clock(row.minute)}</td>
        <td>${escape(probeName(row.probe_id))}</td><td>${escape(modes[row.mode])}</td>
        <td>${round(row.adjusted_lux)}</td><td>${round(row.reference_lux)}</td>
        <td>${signed(row.deviation)}</td><td>${status(row.status)}</td></tr>`).join('')}</tbody></table></div>
      ${drift.missing.length ? `<p class="fine-print">以下凭证缺基准读数，配对在此断开：${drift.missing.map(row =>
        `${escape(probeName(row.probe_id))} ${clock(row.minute)}`).join('、')}</p>` : ''}
      ${drift.unpaired_references.length ? `<p class="fine-print">以下基准读数尚无对应凭证：${drift.unpaired_references.map(row =>
        `${escape(probeName(row.probe_id))} ${clock(row.minute)}`).join('、')}</p>` : ''}
      </details>

      ${drift.confirmations.length ? `<details class="drift-ledger"><summary>班长确认记录 · ${drift.confirmations.length} 条</summary>
        <ol>${drift.confirmations.map(row => `<li>${escape(probeName(row.probe_id))} ${escape(row.day)} ${clock(row.first_minute)}–${clock(row.last_minute)}
          ${status(row.state)} ${row.invalidated_reason ? `<small>${escape(row.invalidated_reason)}</small>` : ''}</li>`).join('')}</ol></details>` : ''}

      <div class="scroll-table"><table><caption>已登记的读数凭证</caption>
      <thead><tr><th>日期和时间</th><th>探头</th><th>探头 lx</th><th>校准 lx</th><th>版本</th></tr></thead>
      <tbody>${readings.map(row => `<tr><td>${escape(row.day)} ${clock(row.minute)}</td>
        <td>${escape(probes.find(p => p.id === row.probe_id)?.code)}</td>
        <td>${round(row.raw_lux)}</td><td><strong>${round(row.adjusted_lux)}</strong></td>
        <td><a href="#calibrations?version=${row.calibration_id}">${escape(row.version)}</a></td></tr>`).join('')}</tbody></table></div>
      ${readings.length ? '' : empty('录入第一个匹配现行窗口的读数后，此表会显示使用的版本。')}
    </section>
    <aside class="paper-form">
      ${canCapture && probes.length ? `<h2>抄录现场读数</h2><form id="convert-form">
        <label>探头<select name="probe_id">${probeOptions(probes)}</select></label>
        <div class="two"><label>日期<input type="date" name="day" value="${releaseDay}" required></label>
        <label>时间<input type="time" name="minute" value="06:12" required></label></div>
        <label>档位<select name="mode">${modeOptions()}</select></label>
        <label>探头原始亮度（lx）<input type="number" name="raw_lux" min="0" max="100000" step="any" value="480" required></label>
        <button type="submit">记入早班交接</button>${inlineError}</form>` : ''}
      ${canCapture && probes.length ? `<h2>补录巡检基准读数</h2><form id="patrol-form">
        <label>探头<select name="probe_id">${probeOptions(probes)}</select></label>
        <div class="two"><label>巡检日期<input type="date" name="day" value="${releaseDay}" required></label>
        <label>测量时间<input type="time" name="minute" value="06:12" required></label></div>
        <label>档位<select name="mode">${modeOptions()}</select></label>
        <label>基准表亮度（lx）<input type="number" name="reference_lux" min="0" max="100000" step="any" required></label>
        <label>补录备注<input name="note" maxlength="180" placeholder="晚到巡检，核对同秒"></label>
        <button type="submit">补录基准读数</button>${inlineError}</form>` : ''}
      <h2>下载今天的交接单</h2>
      <form id="export-form"><label>交接日期<input type="date" name="day" value="${releaseDay}" required></label>
      <button type="submit" class="secondary">导出 CSV</button>${inlineError}</form>
    </aside></div>`;
  handle(root.querySelector('#convert-form'), async form => {
    const data = formData(form, ['probe_id', 'raw_lux']);
    data.minute = minute(data.minute);
    const row = await api().convert(data);
    notify(`已登记 ${clock(row.minute)} · ${round(row.adjusted_lux)} lx。`);
    context.refresh();
  });
  handle(root.querySelector('#patrol-form'), async form => {
    const data = formData(form, ['probe_id', 'reference_lux']);
    data.minute = minute(data.minute);
    if (data.note === '') delete data.note;
    const row = await api().patrol(data);
    notify(`已补录 ${clock(row.minute)} 的基准读数 ${round(row.reference_lux)} lx。`);
    context.refresh();
  });
  for (const form of root.querySelectorAll('[data-confirm]')) {
    handle(form, async () => {
      const note = form.elements.note.value.trim();
      const row = await api().confirmDrift({
        probe_id: Number(form.dataset.probe), evidence_digest: form.dataset.confirm,
        ...(note ? {note} : {}),
      });
      notify(`已确认 ${clock(row.first_minute)}–${clock(row.last_minute)} 的漂移。`);
      context.refresh();
    });
  }
  handle(root.querySelector('#export-form'), async form => {
    const {day} = formData(form);
    const url = URL.createObjectURL(await api().export(day));
    const download = document.createElement('a');
    download.href = url;
    download.download = `light-shift-${day}.csv`;
    download.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
}

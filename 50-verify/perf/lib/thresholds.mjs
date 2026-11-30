#!/usr/bin/env node
// TG-015 阈值源（四个性能入口共用）
//
// 事实源：08 §2.15（唯一的性能门定义方）。脚本正文**不写死任何阈值数字**，
//   一律从本文件读；08 改了阈值，脚本跟着变。
// 读不到（08 文本漂移/缺节）⇒ 调用方按「环境/口径不足」退出 2，**不回落**到硬编码默认值
//   （回落会把"口径丢了"伪装成"跑过了"，见 08 §1.5 / ADR-015）。
//
// 08 §2.15 原文（2026-11-30 核对）：
//   冷启动 ≤ 2 s（10 次中位数）；常驻内存 ≤ 300 MB；1280×1024 静态场景 60 fps（300 帧统计）；
//   8 h 无崩溃、句柄计数无单调增长。
//
// 08 未给、由本仓判据补齐的**短探针常量**（唯一改动位置：下面的 SCRIPT_CONSTANTS）：
//   memory.probe_seconds / sample_seconds / settle_seconds —— 稳定态采样时长、间隔与静置预热（08 只给"常驻内存 ≤300 MB"）
//   fps.default_seconds                  —— 交互驱动时长（08 只给"300 帧统计"的帧样本口径）
//   soak.default_minutes / settle_seconds —— 默认短探针时长、采样前静置预热（08 的 8 h 是全量口径，用 --hours 8 才覆盖）
//   soak.rss_growth_max_mb_per_hour      —— 08 只约束"句柄计数无单调增长"，没给 RSS 增长阈值；
//                                           这里登记本判据的临时口径，等 08 补齐后改读 08。
import fs from 'node:fs';
import { abs } from '../../lib/run.mjs';

export const DOC_REL = '30-design/设计文档包/08-判据先行与界面检测设计说明.md';

// 08 §2.15 未覆盖的口径（短探针常量，改这里、不改四个脚本）
export const SCRIPT_CONSTANTS = {
  memory: { probe_seconds: 30, sample_seconds: 2, settle_seconds: 10 },
  fps: { default_seconds: 10 },
  soak: { default_minutes: 5, settle_seconds: 15, rss_growth_max_mb_per_hour: 32 },
  startup: { window_timeout_ms: 40000, render_timeout_ms: 40000 },
};

function section215() {
  const text = fs.readFileSync(abs(DOC_REL), 'utf8');
  const start = text.indexOf('### 2.15');
  if (start < 0) return '';
  const end = text.indexOf('\n---', start);
  return text.slice(start, end > start ? end : text.length);
}

// 返回 { ok, error, startup, memory, fps, soak, source, section }
export function readThresholds() {
  const sec = section215();
  const base = { source: DOC_REL, section: '08 §2.15' };
  if (!sec) return { ...base, ok: false, error: `阈值源缺节：${DOC_REL} 里找不到「### 2.15」` };

  const mStartup = sec.match(/冷启动\s*≤\s*([\d.]+)\s*s（(\d+)\s*次中位数）/);
  const mMemory = sec.match(/常驻内存\s*≤\s*([\d.]+)\s*MB/);
  const mFps = sec.match(/([\d.]+)\s*fps（(\d+)\s*帧统计）/);
  const mSoak = sec.match(/([\d.]+)\s*h\s*无崩溃/);
  const miss = [];
  if (!mStartup) miss.push('「冷启动 ≤ N s（N 次中位数）」');
  if (!mMemory) miss.push('「常驻内存 ≤ N MB」');
  if (!mFps) miss.push('「N fps（N 帧统计）」');
  if (!mSoak) miss.push('「N h 无崩溃」');
  if (miss.length) {
    return { ...base, ok: false, error: `阈值源不可解析：08 §2.15 缺 ${miss.join('、')}（原文漂移？）` };
  }
  return {
    ...base,
    ok: true,
    error: null,
    startup: {
      max_ms: Number(mStartup[1]) * 1000,
      samples: Number(mStartup[2]),
      quote: mStartup[0],
    },
    memory: { max_mb: Number(mMemory[1]), quote: mMemory[0] },
    fps: { min_fps: Number(mFps[1]), frames: Number(mFps[2]), quote: mFps[0] },
    soak: { hours: Number(mSoak[1]), quote: mSoak[0] },
  };
}

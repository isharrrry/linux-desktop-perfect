#!/usr/bin/env node
// MOD-63 托管钩子构建入口（一条命令、可复现）
//
// 依赖：
//   - .NET SDK 10.0.401（钉点 40-build/global.json:3，sdk.version / rollForward=latestFeature；
//     默认用 PATH 里的 dotnet，可用 LDP_SDK_DOTNET 覆盖）
//   - 无 NuGet 包依赖（winforms-a11y.csproj 无 PackageReference）
//   - 构建从本目录向上找到 40-build/global.json，派生构建只认 10.0.401
//
// 产物（**不入库**）：
//   40-build/appliers/winforms-a11y/bin/Release/net10.0/winforms-a11y.dll
//   .gitignore:15 的 `40-build/**/bin/` 已覆盖它（.pdb/.deps.json 同理）；仓库只提交源码 + 本脚本。
//
// 用法：
//   node 40-build/appliers/winforms-a11y/build.mjs
//   输出：产物路径、字节数、sha256；构建失败非 0 退出。
//
// 构建后怎么装/怎么挂载：见同目录 README.md 的「三步复现」。
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '../../..');
const PROJ = path.join(HERE, 'winforms-a11y.csproj');
const OUT = path.join(HERE, 'bin/Release/net10.0/winforms-a11y.dll');
const SDK = process.env.LDP_SDK_DOTNET || 'dotnet';

const fail = (code, msg) => {
  console.error(`ERROR ${code} ${msg}`);
  process.exit(1);
};

if (!fs.existsSync(PROJ)) fail('LDP-E-BUILD-201', `缺工程文件：${path.relative(ROOT, PROJ)}`);

// 固定输出路径 = csproj 的默认布局（TargetFramework net10.0 / AssemblyName winforms-a11y）。
const r = spawnSync(SDK, ['build', PROJ, '-c', 'Release', '--nologo', '-v', 'minimal'], {
  cwd: HERE,
  encoding: 'utf8',
  timeout: 300000,
  env: { ...process.env, DOTNET_CLI_TELEMETRY_OPTOUT: '1' },
});
const stdout = r.stdout || '';
const stderr = r.stderr || '';
process.stdout.write(stdout);
process.stderr.write(stderr);
if (r.error) fail('LDP-E-BUILD-202', `无法执行 ${SDK} build：${r.error.message}`);
if (r.status !== 0) fail('LDP-E-BUILD-203', `${SDK} build 失败（exit=${r.status}）；原始输出见上`);

if (!fs.existsSync(OUT)) fail('LDP-E-BUILD-204', `构建成功但产物不存在：${path.relative(ROOT, OUT)}（检查 TargetFramework/AssemblyName）`);
const bytes = fs.statSync(OUT).size;
const sha = crypto.createHash('sha256').update(fs.readFileSync(OUT)).digest('hex');

const sdkVer = spawnSync(SDK, ['--version'], { encoding: 'utf8' }).stdout?.trim() || '(未知)';
console.log(`构建完成（SDK ${sdkVer}，dotnet=${SDK}）`);
console.log(`产物:   ${path.relative(ROOT, OUT)}`);
console.log(`字节:   ${bytes}`);
console.log(`sha256: ${sha}`);
console.log('安装/挂载: node 40-build/pack/install-runtime.mjs（或见同目录 README.md 的三步复现）');

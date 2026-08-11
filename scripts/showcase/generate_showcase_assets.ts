import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import {
  SHOWCASE_SCENES,
  type ShowcaseScene,
} from "../../apps/web/e2e/showcase/scenes.ts";

export const SHOWCASE_ASSET_PATHS = {
  subtitles: "artifacts/showcase/fde-demo.zh-CN.srt",
  manifest: "artifacts/showcase/scene-manifest.json",
  narration: "docs/showcase/fde-demo-narration.md",
  onePager: "docs/showcase/fde-interview-one-pager.md",
} as const;

interface MainTimelineItem {
  readonly scene: ShowcaseScene;
  readonly startMs: number;
  readonly endMs: number;
}

interface SubtitleCue {
  readonly startMs: number;
  readonly endMs: number;
  readonly lines: readonly string[];
}

const REPO_ROOT = fileURLToPath(new URL("../../", import.meta.url));
const MAX_SUBTITLE_LINE_LENGTH = 24;

function mainTimeline(): readonly MainTimelineItem[] {
  let cursorMs = 0;
  return SHOWCASE_SCENES.filter((scene) => scene.track === "main").map(
    (scene) => {
      const item = {
        scene,
        startMs: cursorMs,
        endMs: cursorMs + scene.minDwellMs,
      };
      cursorMs = item.endMs;
      return item;
    },
  );
}

function splitReadableLines(
  value: string,
  maxLength = MAX_SUBTITLE_LINE_LENGTH,
): readonly string[] {
  const lines: string[] = [];
  let remaining = value.replace(/\s+/g, " ").trim();

  while (Array.from(remaining).length > maxLength) {
    const characters = Array.from(remaining);
    const minimumSoftBreak = Math.floor(maxLength * 0.55);
    let breakAt = maxLength;

    for (let index = maxLength - 1; index >= minimumSoftBreak; index -= 1) {
      const character = characters[index];
      if (/\s/.test(character)) {
        breakAt = index;
        break;
      }
      if (/[，。！？；：、]/.test(character)) {
        breakAt = index + 1;
        break;
      }
    }

    const line = characters.slice(0, breakAt).join("").trim();
    if (line) {
      lines.push(line);
    }
    remaining = characters.slice(breakAt).join("").trim();
  }

  if (remaining) {
    lines.push(remaining);
  }
  return lines;
}

function sceneSubtitleCues(item: MainTimelineItem): readonly SubtitleCue[] {
  const source = `${item.scene.title}。${item.scene.explanation} ${item.scene.narration}`;
  const lines = splitReadableLines(source);
  const pages: string[][] = [];

  for (let index = 0; index < lines.length; index += 2) {
    pages.push(lines.slice(index, index + 2));
  }

  return pages.map((page, index) => {
    const startMs =
      item.startMs + Math.floor((item.scene.minDwellMs * index) / pages.length);
    const nextStartMs =
      item.startMs +
      Math.floor((item.scene.minDwellMs * (index + 1)) / pages.length);
    return {
      startMs,
      endMs: nextStartMs - 1,
      lines: page,
    };
  });
}

export function formatSrtTimestamp(milliseconds: number): string {
  const safeMilliseconds = Math.max(0, Math.floor(milliseconds));
  const hours = Math.floor(safeMilliseconds / 3_600_000);
  const minutes = Math.floor((safeMilliseconds % 3_600_000) / 60_000);
  const seconds = Math.floor((safeMilliseconds % 60_000) / 1_000);
  const remainder = safeMilliseconds % 1_000;

  return (
    [
      String(hours).padStart(2, "0"),
      String(minutes).padStart(2, "0"),
      String(seconds).padStart(2, "0"),
    ].join(":") + `,${String(remainder).padStart(3, "0")}`
  );
}

function renderSubtitles(timeline: readonly MainTimelineItem[]): string {
  const cues = timeline.flatMap(sceneSubtitleCues);
  return `${cues
    .map(
      (cue, index) =>
        `${index + 1}\n${formatSrtTimestamp(cue.startMs)} --> ${formatSrtTimestamp(
          cue.endMs,
        )}\n${cue.lines.join("\n")}`,
    )
    .join("\n\n")}\n`;
}

function renderManifest(timeline: readonly MainTimelineItem[]): string {
  const timelineByOrder = new Map(
    timeline.map((item) => [item.scene.order, item]),
  );
  const mainDurationMs = timeline.at(-1)?.endMs ?? 0;
  const payload = {
    schema: "showcase-scene-manifest.v1",
    locale: "zh-CN",
    generatedFrom: "apps/web/e2e/showcase/scenes.ts",
    mainDurationMs,
    tracks: {
      main: SHOWCASE_SCENES.filter((scene) => scene.track === "main").length,
      appendix: SHOWCASE_SCENES.filter((scene) => scene.track === "appendix")
        .length,
    },
    scenes: SHOWCASE_SCENES.map((scene) => {
      const timelineItem = timelineByOrder.get(scene.order);
      return {
        ...scene,
        expectedText: [...scene.expectedText],
        timeline: timelineItem
          ? {
              startMs: timelineItem.startMs,
              endMs: timelineItem.endMs,
              durationMs: scene.minDwellMs,
            }
          : null,
      };
    }),
  };

  return `${JSON.stringify(payload, null, 2)}\n`;
}

function formatDuration(milliseconds: number): string {
  const totalSeconds = Math.floor(milliseconds / 1_000);
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `${minutes} 分 ${String(seconds).padStart(2, "0")} 秒`;
}

function renderNarrationTrack(
  heading: string,
  scenes: readonly ShowcaseScene[],
): readonly string[] {
  const lines = [`## ${heading}`, ""];
  for (const scene of scenes) {
    lines.push(
      `### ${String(scene.order).padStart(3, "0")}　${scene.title}`,
      "",
      `- 路由：\`${scene.route}\``,
      `- 最短停留：${formatDuration(scene.minDwellMs)}`,
      `- 画面锚点：${scene.expectedText.map((text) => `\`${text}\``).join("、")}`,
      `- 说明卡：${scene.explanation}`,
      "",
      `旁白：${scene.narration}`,
      "",
    );
  }
  return lines;
}

function renderNarration(timeline: readonly MainTimelineItem[]): string {
  const mainScenes = SHOWCASE_SCENES.filter((scene) => scene.track === "main");
  const appendixScenes = SHOWCASE_SCENES.filter(
    (scene) => scene.track === "appendix",
  );
  const lines = [
    "# FDE 面试演示逐镜头旁白",
    "",
    "> 本文由 `apps/web/e2e/showcase/scenes.ts` 自动生成。请修改场景源后运行 `npm --prefix apps/web run showcase:assets`，不要直接维护第二份镜头顺序。",
    "",
    `主片共 ${mainScenes.length} 个场景，最短时长 ${formatDuration(
      timeline.at(-1)?.endMs ?? 0,
    )}；附录共 ${appendixScenes.length} 个场景。录制可延长真实页面等待，但不得缩短说明卡的最短停留时间。`,
    "",
    ...renderNarrationTrack("主片", mainScenes),
    ...renderNarrationTrack("附录", appendixScenes),
  ];

  return `${lines.join("\n").trimEnd()}\n`;
}

function renderOnePager(timeline: readonly MainTimelineItem[]): string {
  const mainScenes = SHOWCASE_SCENES.filter((scene) => scene.track === "main");
  const appendixScenes = SHOWCASE_SCENES.filter(
    (scene) => scene.track === "appendix",
  );
  const mainDurationMs = timeline.at(-1)?.endMs ?? 0;
  const mainStory = mainScenes.map((scene) => scene.title).join(" → ");

  return `# Enterprise RAG V2｜FDE 面试一页说明

> 本文由场景单一事实源自动生成；当前主片 ${mainScenes.length} 个场景、最短 ${formatDuration(mainDurationMs)}，另有 ${appendixScenes.length} 个附录场景。

## 一句话定位

这是一套面向制造业的企业数据与知识分析系统：用户描述业务目标，系统在身份、权限和业务口径约束下自动选择资源，执行受管查询或知识检索，治理证据，形成可验证分析并交付可追溯报告；线上异常再进入 Trace、评测和 Bad Case 闭环。

主片路径：${mainStory}。

## 五层主链

| 层 | 责任 | 不做什么 |
| --- | --- | --- |
| Query Routing | 规范化问题、读取一次会话上下文、解析确定性槽位、授权资源选择与澄清 | 不检索、不查库、不写答案 |
| Execution | 规划步骤并调用已登记能力，控制预算、超时、重试与失败 | 不扩大授权范围、不拼最终叙述 |
| Evidence | 统一工具结果、去重、保留来源与版本、判断充分性 | 不泄露原始敏感字段、不虚构引用 |
| Analysis | 基于已治理证据形成 Claim、计算、解释、限制与建议 | 不直接访问数据库或向量库 |
| Delivery | 把已验证结果组织为答案、表格、图表、引用和报告制品 | 不重新计算或绕过 Evidence |

跨层始终保留 request、trace、actor、workspace、authorized scope、release 与数据/索引版本；RBAC、只读查询、字段策略、Evidence/Citation 校验不能被功能开关绕过。

## 可证明的数据事实

- 经营分析读取 \`validation_snapshot\`：它是来自真实测试表的只读本地快照，不是构造 Smoke 数据，也不是 Oracle 实时直连。画面必须展示数据截止时间和限制。
- 当前知识检索是 **xlsx-only active index**。只有进入 \`xlsx-v2\` 活动索引的内容可作为证据；PDF 即使已上传，也不能在未完成重建、激活与回归验证前宣称可检索。
- 五层 Trace 优先展示新生成的 \`operation-snapshot.v1\`。旧历史请求可能只有 Legacy 或部分字段，未记录就明确标记，不能反推伪造耗时。
- 执行对比、答案复核和评测依赖真实历史记录与相应开关；没有记录时展示真实空态，不用前端 Mock 补齐。

## 业务价值与 FDE 特征

- 用户不用记忆文件或数据库位置；自动资源路由只在已授权目录内选择候选，并保留指定范围和全部授权资源的高级入口。
- Query Catalog、确定性业务槽位、行列策略和只读数据访问把自然语言请求约束成可审计执行，而不是自由 Text-to-SQL。
- Citation 从 Evidence 到前端保持单一契约；事实、计算、推断和建议有清晰边界。
- Observability、Bad Case、冻结评测与回滚门禁把一次交付变成可持续改进的工程系统。

## 已知限制与诚实边界

- 数据字典和模型配置是**规划中**页面，目前只说明接入条件，不连接运行时 API，也不计入已交付能力。
- 当前演示采用独立 API/Web 的本地部署链路，录制器不会代替运维启动服务；它证明可重复的产品链路，不等同于高可用生产部署。
- 报告主片以已验证 XLSX 为稳定制品。PDF 生成还依赖隔离 Chromium，只有预检通过才可进入附录。
- Playwright 使用受支持的系统 Chrome/Edge 或显式浏览器可执行文件。FFmpeg 与 \`ffprobe\` 不随项目捆绑；缺失时只能审查原始 WebM，不能把通用 MP4 作为已验收交付。
- 主片只执行登录、普通会话、业务查询和读取既有制品；不现场改权限、账号、知识索引、模型、Bad Case 状态或实验记录。

## 面试追问

1. **为什么不是一个更大的 RAG Service？** 五层通过类型契约连接，RAG 只是跨层能力组合；这样可以替换检索或分析实现，而不复制第二条编排链。
2. **怎样防止模型越权查数？** Router 先确定身份与 ScopeGrant，Execution 只能调用 Query Catalog 白名单能力；重试不得扩大租户、资源、行或字段范围，数据库保持只读。
3. **怎么证明回答不是模型编的？** Evidence 保留来源、版本和证据 ID，Analysis 的重要 Claim 必须绑定证据，Delivery 使用同一 Citation 契约；Trace 能沿 request_id 回查。
4. **为什么历史五层快照不完整？** Operation Snapshot 是后续引入的正式契约，旧请求没有当时未采集的数据。系统诚实显示 Legacy/未记录，新演示请求用于完整证明。
5. **离真正的制造业经营分析 Agent 还差什么？** 需要继续建设指标语义层、生产数据连接与数据质量、更多受管工具、审批写回、跨系统工作流、线上规模评测以及高可用部署；当前作品重点证明受控查询、证据治理和质量闭环基础。
`;
}

export function buildShowcaseAssetContents(): Readonly<Record<string, string>> {
  const timeline = mainTimeline();
  return {
    [SHOWCASE_ASSET_PATHS.subtitles]: renderSubtitles(timeline),
    [SHOWCASE_ASSET_PATHS.manifest]: renderManifest(timeline),
    [SHOWCASE_ASSET_PATHS.narration]: renderNarration(timeline),
    [SHOWCASE_ASSET_PATHS.onePager]: renderOnePager(timeline),
  };
}

function assetPath(relativePath: string): string {
  return resolve(REPO_ROOT, relativePath);
}

export function writeShowcaseAssets(
  assets = buildShowcaseAssetContents(),
): readonly string[] {
  const written: string[] = [];
  for (const [relativePath, content] of Object.entries(assets)) {
    const outputPath = assetPath(relativePath);
    mkdirSync(dirname(outputPath), { recursive: true });
    writeFileSync(outputPath, content, "utf8");
    written.push(relativePath);
  }
  return written;
}

export function findStaleShowcaseAssets(
  assets = buildShowcaseAssetContents(),
): readonly string[] {
  const stale: string[] = [];
  for (const [relativePath, expectedContent] of Object.entries(assets)) {
    const outputPath = assetPath(relativePath);
    if (
      !existsSync(outputPath) ||
      readFileSync(outputPath, "utf8") !== expectedContent
    ) {
      stale.push(relativePath);
    }
  }
  return stale;
}

export function runShowcaseAssetGenerator(args: readonly string[]): number {
  const unknownArgs = args.filter((argument) => argument !== "--check");
  if (unknownArgs.length > 0) {
    console.error("仅支持 --check 参数。");
    return 2;
  }

  if (args.includes("--check")) {
    const stale = findStaleShowcaseAssets();
    if (stale.length > 0) {
      console.error(`以下演示资产需要重新生成：\n${stale.join("\n")}`);
      return 1;
    }
    console.log("演示资产与 scenes.ts 一致。");
    return 0;
  }

  const written = writeShowcaseAssets();
  console.log(`已生成 ${written.length} 个演示资产：\n${written.join("\n")}`);
  return 0;
}

const entryPoint = process.argv[1];
if (entryPoint && resolve(entryPoint) === fileURLToPath(import.meta.url)) {
  process.exitCode = runShowcaseAssetGenerator(process.argv.slice(2));
}

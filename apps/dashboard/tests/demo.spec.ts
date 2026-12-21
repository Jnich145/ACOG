import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";
import type { Asset, Job } from "../lib/types";

const base = "http://127.0.0.1:8137/api/v1";

for (const interrupted of [false, true]) {
  test(
    interrupted
      ? "retry from the UI preserves the original plan"
      : "all three stages finish once",
    async ({ page, request }, info) => {
      const mode = await request.get(base + "/health/mode");
      expect(await mode.json()).toEqual({
        text_mode: "fixture",
        media_mode: "fake",
      });
      const errors: string[] = [];
      page.on("pageerror", (error) => errors.push(error.message));
      page.on("request", (req) => {
        if (
          !["http://127.0.0.1:3137", "http://127.0.0.1:8137"].includes(
            new URL(req.url()).origin,
          )
        )
          errors.push(req.url());
      });
      await page.goto("/demo");
      const dispatched = page.waitForResponse(
        (r) =>
          r.url().includes("/run-stage-1?fixture_only=true") &&
          r.request().method() === "POST",
      );
      await page
        .getByRole("button", {
          name: interrupted
            ? "Simulate a scripting failure"
            : "Run all three stages",
        })
        .click();
      const first = await dispatched;
      expect(first.status()).toBe(202);
      const id = (await first.json()).data.episode_id;
      const outputs = async (): Promise<Asset[]> => {
        const response = await request.get(base + "/assets/episode/" + id);
        expect(response.status()).toBe(200);
        return (await response.json()).data;
      };
      let originalPlan;
      if (interrupted) {
        const retry = page.getByRole("button", {
          name: "Resume from Scripting",
        });
        await expect(retry).toBeVisible();
        const before = await outputs();
        expect(before.map((a) => a.type)).toEqual(["plan"]);
        originalPlan = before[0].id;
        if (process.env.CAPTURE_SCREENSHOTS)
          await page.screenshot({
            path: info.outputPath("interrupted.png"),
            fullPage: true,
          });
        await retry.click();
      }
      await expect(
        page.getByText("Ready for review", { exact: true }),
      ).toBeVisible();
      await expect(
        page.getByRole("button", { name: "Resume from Scripting" }),
      ).toHaveCount(0);
      const artifacts = await outputs();
      expect(artifacts.map((a) => a.type).sort()).toEqual([
        "metadata",
        "plan",
        "script",
      ]);
      for (const asset of artifacts) {
        expect(asset.provider).toBe("fixture");
        expect(asset.size_bytes).toBeGreaterThan(0);
      }
      if (interrupted)
        expect(artifacts.find((a) => a.type === "plan")?.id).toBe(originalPlan);
      const jobs: Job[] = (
        await (await request.get(base + "/jobs/episode/" + id)).json()
      ).data;
      expect(
        jobs
          .filter((j) => j.stage !== "stage_1_pipeline")
          .reverse()
          .map((j) => [j.stage, j.status]),
      ).toEqual([
        ["planning", "completed"],
        ...(interrupted ? [["scripting", "failed"]] : []),
        ["scripting", "completed"],
        ["metadata", "completed"],
      ]);
      expect(
        jobs.filter((j) => j.stage === "stage_1_pipeline").map((j) => j.status),
      ).toEqual(interrupted ? ["completed", "failed"] : ["completed"]);
      expect(
        jobs.every((job) => !Number(job.cost_usd) && !Number(job.tokens_used)),
      ).toBe(true);
      const repeat = await request.post(
        base + "/pipeline/episodes/" + id + "/run-stage-1?fixture_only=true",
      );
      expect([400, 409, 422]).toContain(repeat.status());
      expect((await outputs()).map((a) => a.id)).toEqual(
        artifacts.map((a) => a.id),
      );
      if (interrupted && process.env.CAPTURE_SCREENSHOTS)
        await page.screenshot({
          path: info.outputPath("recovered.png"),
          fullPage: true,
        });
      const saved = page.waitForEvent("download");
      await page.getByRole("link", { name: /script\.md/ }).click();
      const download = await saved;
      expect(download.suggestedFilename()).toBe("script.md");
      expect(await readFile(await download.path(), "utf8")).toContain(
        "The following bus picks up fewer people",
      );
      await page.getByRole("link", { name: /Inspect 3 artifacts/ }).click();
      await expect(
        page.getByRole("button", { name: "Script", exact: true }),
      ).toBeVisible();
      await page.getByRole("button", { name: "Script", exact: true }).click();
      await expect(
        page.getByText(/The following bus picks up fewer people/).first(),
      ).toBeVisible();
      await page.reload();
      await expect(
        page.getByRole("button", { name: "Metadata", exact: true }),
      ).toBeVisible();
      expect(errors).toEqual([]);
    },
  );
}

test("mobile layout fits and a live API cannot start the demo", async ({
  page,
}) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/demo");
  await expect(
    page.getByRole("button", { name: "Run all three stages" }),
  ).toBeVisible();
  expect(
    await page.evaluate(() => document.body.scrollWidth <= innerWidth),
  ).toBe(true);
  await page.route("**/health/mode", (route) =>
    route.fulfill({ json: { text_mode: "live", media_mode: "fake" } }),
  );
  await page.reload();
  await expect(page.getByText(/Demo unavailable/)).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Run all three stages" }),
  ).toHaveCount(0);
});

test("the episode view polls past an initially empty dispatch response", async ({
  page,
  request,
}) => {
  expect(await (await request.get(base + "/health/mode")).json()).toEqual({
    text_mode: "fixture",
    media_mode: "fake",
  });
  const channel = (
    await (
      await request.post(base + "/channels", {
        data: {
          name: "Delayed dispatch " + crypto.randomUUID().slice(0, 8),
          persona: {
            name: "Alex",
            background: "Local transit writer",
            voice: "Casual",
          },
        },
      })
    ).json()
  ).data;
  const episode = (
    await (
      await request.post(base + "/episodes?channel_id=" + channel.id, {
        data: {
          title: "Delayed dispatch",
          idea_brief: "A two-stop bus example",
        },
      })
    ).json()
  ).data;
  const path = base + "/pipeline/episodes/" + episode.id;
  let sent = false;
  let polls = 0;
  await page.route(path + "/run-stage-1*", async (route) => {
    if (route.request().method() === "POST") {
      expect(route.request().url()).toContain("fixture_only=true");
      sent = true;
    }
    await route.continue();
  });
  await page.route(path + "/status", async (route) => {
    const result = await route.fetch();
    const json = await result.json();
    if (sent && ++polls === 1) json.data.active_jobs = [];
    await route.fulfill({ response: result, json });
  });
  await page.goto("/episodes/" + episode.id);
  await expect(page.getByText("Fixture mode · Stage 1 demo")).toBeVisible();
  await page.getByRole("button", { name: "Run Stage 1", exact: true }).click();
  await expect.poll(() => polls).toBeGreaterThanOrEqual(2);
  await expect(
    page.getByRole("button", { name: "Script", exact: true }),
  ).toBeVisible();
});

// Screenshots of the invented data: node shots.mjs [overview|decisions|settings] [metric]
import { open, run, output } from "./lib.mjs";
const [tab = "overview", metric = ""] = process.argv.slice(2);
await run(
  [1280, 390].flatMap((width) =>
    ["light", "dark"].map((theme) => [
      `${tab} ${metric} ${theme} ${width}`,
      async () => {
        const { page } = await open({
          width,
          theme,
          query: `?tab=${tab}${metric && "&metric=" + metric}`,
        });
        await page.waitForTimeout(1500);
        await page.screenshot({
          path: `${output}/${tab}${metric && "-" + metric}-${theme}-${width}.png`,
          fullPage: true,
        });
        await page.close();
      },
    ]),
  ),
);

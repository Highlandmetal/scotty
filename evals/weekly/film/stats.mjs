// The weekly film's second page, a stat sheet whose numbers count up: PUPPETEER=.../puppeteer-core node stats.mjs RUN_DIR OUT.mp4
// Every number but OPTIMUS is read from the run's own files.
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { homedir } from 'node:os'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'

const [run, out] = process.argv.slice(2), FPS = 30, SECS = 8
const read = f => JSON.parse(readFileSync(join(run, f)))
const design = read('robot/design.json'), timing = read('timing.json'), hist = read('history.json').at(-1)
// Out of ten, set by hand with the owner: Optimus is built, walks, and uses its hands; ours is sized about right and stands and squats in simulation only.
const OPTIMUS = 0.5
const data = {
  number: +hist.version.slice(1), model: hist.model.replace(/^claude-(\w+)-(\d+)-(\d+).*/, '$1 $2.$3'),
  rows: [['Design time', Math.round(timing.minutes), 'time'], ['Tokens written', Math.round(timing.tokens.written / 1000), 'k'], ['AI cost', Math.round(timing.cost_usd), 'usd'],
    ['Parts', design.parts.length, 'n'], ['Motors', Object.keys(design.robot.motors).length, 'n'], ['vs Tesla Optimus', OPTIMUS, 'ten']],
  small: 'Our own rating. A design on paper, not built yet.',
}
console.log(JSON.stringify(data))

// shortcut: puppeteer-core is borrowed from wherever PUPPETEER points; give the folder a package.json if this ever runs elsewhere
const puppeteer = createRequire(import.meta.url)(process.env.PUPPETEER)
const browser = await puppeteer.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', args: ['--hide-scrollbars'] })
const page = await browser.newPage()
page.on('pageerror', e => { throw e })
await page.setViewport({ width: 1080, height: 1920 })
await page.goto(pathToFileURL(join(import.meta.dirname, 'stats.html')).href)
const font = readFileSync(join(homedir(), 'Library/Fonts/Outrider-Bold.ttf')).toString('base64')
await page.evaluate(async (font, data) => {
  document.fonts.add(await new FontFace('Outrider', `url(data:font/ttf;base64,${font})`).load())
  build(data)
}, font, data)
const shot = async t => {
  await page.evaluate(t => render(t), t)
  return page.screenshot({ type: 'jpeg', quality: 95 })
}
const ff = spawn('ffmpeg', ['-v', 'error', '-y', '-f', 'image2pipe', '-framerate', FPS, '-c:v', 'mjpeg', '-i', '-', '-c:v', 'libx264', '-crf', '16', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', out], { stdio: ['pipe', 'inherit', 'inherit'] })
for (let i = 0; i < SECS * FPS; i++) if (!ff.stdin.write(await shot(i / FPS))) await once(ff.stdin, 'drain')
ff.stdin.end()
const [code] = await once(ff, 'close')
if (code) process.exitCode = code
await browser.close()

import {defineConfig} from '@playwright/test';
const root=process.env.LUCKY24_LIVE_ROOT;
if(!root?.startsWith('/tmp/lucky24-live-'))throw Error('An isolated V24 live root is required');
export default defineConfig({testDir:'./e2e',testMatch:process.env.LUCKY24_BROWSER_SPEC||'planning-v24.spec.ts',workers:1,retries:0,timeout:600000,outputDir:root+'/browser-results',reporter:[['list'],['json',{outputFile:root+'/browser-results.json'}]],use:{actionTimeout:20000,baseURL:process.env.LUCKY24_WEB_URL,viewport:{width:390,height:844},launchOptions:{executablePath:process.env.LUCKY_BROWSER_EXECUTABLE},screenshot:'only-on-failure'}});

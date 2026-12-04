import {defineConfig} from '@playwright/test';
const root=process.env.LUCKY26_ROOT,scenario=process.env.LUCKY26_CASE;
if(!root?.startsWith('/tmp/lucky24-live-v26-')||!scenario)throw Error('Isolated V26 root required');
export default defineConfig({testDir:'./e2e',testMatch:'planning-v26.spec.ts',workers:1,retries:0,timeout:600000,outputDir:root+'/'+scenario+'/browser',reporter:[['list'],['json',{outputFile:root+'/'+scenario+'/browser-results.json'}]],use:{actionTimeout:20000,baseURL:process.env.LUCKY26_WEB_URL,viewport:{width:390,height:844},launchOptions:{executablePath:process.env.LUCKY_BROWSER_EXECUTABLE},screenshot:'only-on-failure'}});

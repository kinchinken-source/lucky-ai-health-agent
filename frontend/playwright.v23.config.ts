import {defineConfig} from '@playwright/test';
// Uses only an explicitly started isolated real-Provider service. Never starts a demo or production service.
if(!process.env.LUCKY23_LIVE_ROOT)throw Error('Set an isolated LUCKY23_LIVE_ROOT and start the V23 acceptance service first');
export default defineConfig({testDir:'./e2e',testMatch:'planning-v23.spec.ts',workers:1,retries:0,timeout:600000,outputDir:process.env.LUCKY23_LIVE_ROOT+'/browser-results',reporter:[['list'],['json',{outputFile:process.env.LUCKY23_LIVE_ROOT+'/browser-results.json'}]],use:{actionTimeout:20000,baseURL:'http://127.0.0.1:5196',viewport:{width:390,height:844},launchOptions:{executablePath:process.env.LUCKY_BROWSER_EXECUTABLE},screenshot:'only-on-failure'}});

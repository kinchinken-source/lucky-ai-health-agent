import {defineConfig} from '@playwright/test';
const root=process.env.LUCKY27_ROOT;
if(!root?.startsWith('/tmp/lucky27-protected-qa-'))throw Error('A dedicated protected synthetic instance is required');
export default defineConfig({testDir:'./e2e',testMatch:'release-v27.spec.ts',workers:1,retries:0,timeout:240000,outputDir:root+'/browser',reporter:[['list'],['json',{outputFile:root+'/browser-results.json'}]],use:{baseURL:'http://127.0.0.1:18229',viewport:{width:390,height:844},actionTimeout:15000,trace:'off',launchOptions:{executablePath:process.env.LUCKY_BROWSER_EXECUTABLE},screenshot:'only-on-failure'}});

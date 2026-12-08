/* JeeSite 开发面板初始化 */
(async function boot() {
  bindPanel();
  await loadEnv();
  await loadSuites();
  await loadProjects();
  if (!state.projects.length) {
    term('[init] 尚未注册工程；点击「＋ 新建工程」开始', '');
  }
})();

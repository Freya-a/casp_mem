# CASP 后台续跑

任务由用户级 systemd 瞬时服务 `casp-repair-e2e-20261202.service` 执行；当前账户已启用 linger。断开 SSH 或关闭客户端屏幕不影响该服务，只要服务器保持开机且不休眠。瞬时服务不保证服务器重启后自动恢复。

任务从同版本的交互式结果中复用已完成且具有数据库回读的样本；其余样本在独立目录重新执行。启动时校验源码散列并重跑回归测试，过程每 5 秒更新状态。运行期间修改代码、配置或数据集会阻止混合不同版本的结果。

```bash
cat /home/shu1004/ld/system/casp_mem_project/results/e2e_repair_detached_20261202/status.json
systemctl --user status casp-repair-e2e-20261202.service
tail -f /home/shu1004/ld/system/casp_mem_project/results/e2e_repair_detached_20261202/runner-attempt-1.log
```

`state` 为 `running` 表示进行中，`complete` 表示 11 条结果及回读已合并并生成报告；`blocked` 表示检查未通过或结果不完整，具体原因见状态及日志。服务成功结束后瞬时单元可能被 systemd 卸载，`status.json` 和结果文件会保留。

完成后，合并结果在 `combined/`；前后对照及完整数据库回读分别在项目的 `results/e2e_repair_20261202/comparison.md` 和 `results/e2e_repair_20261202/database_readback.md`。这些报告在 `state=complete` 前可能还是旧的中间结果。

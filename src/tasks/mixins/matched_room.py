"""匹配房间战斗骨架 Mixin（MatchedRoomBattleMixin）：系统匹配进房后的「等队友→开打→结算→散房」循环。

适用场景：石距/年兽等通过组队大厅「自动匹配」进入**别人组织的房间**
或系统房，进房后没有邀请/等好友到位的建队语义——战斗循环统一为本骨架：
等首个队友入房（等不到照常开局）→ 点房间右下「挑战」（队长位；成员位点不中即跟随）
→ 等准备页/战斗界面 → 点准备+自动准备 → 检测自动 → Find_finish 结算 → 循环或散房收工。

素材实证（tools/ocr_audit.py 真实引擎 + 像素量测，spec/report 存 agentP）：
- 房间右下「挑战」模板 Challenge_Featrue 跨房间实测 0.965-0.997（193 石距/191 金币/
  114 经验妖怪房间同族）；房间存活判据=左上「协战队伍」标题（55/114/193 同框）；
- 准备页「准备/自动准备」与战斗界面判据沿用真八岐大蛇同框移植起点（年兽/石距准备页
  按钮实测位置 NEEDS LIVE，模板未命中时「准备」OCR 兜底）；
- 战斗结束识别沿用基类 _wait_battle_result 两条线（Battle_Finish 模板 / 「点击屏幕
  继续」OCR），谁先出现处理谁。

依赖（混入方须同时提供）：
- BaseTeamDungeonTask：_lock_team / _wait_battle_result（super 链）/ _exit_with_back_confirm /
  EXIT_CONFIRM_BOX / TEAM_SLOT_BOXES / AttackNumber / _attack_total_text；
- TeamHubNavigator：ROOM_TITLE_BOX / ROOM_TITLE_PATTERN（_still_in_room 房间存活判据）。

NEEDS LIVE（如实标注）：匹配进房后的队长/成员身份与房间持续时间未实证——
「挑战」点不中按成员跟随处理、打完一场房间即散按收工处理，两头都兜住。
"""


class MatchedRoomBattleMixin:
    """匹配房间战斗循环能力（与建队路 leader_battle 的 AND 语义完全不同）。

    纯机制 Mixin（不声明配置）；混入类须同时继承 BaseTeamDungeonTask 并混入
    TeamHubNavigator（房间标题判据），见模块文档依赖清单。
    """

    # ── 匹配房间战斗链（ROOM_CHALLENGE/READY/AUTO_READY/BATTLE_UI 四框已单源到
    #    BaseTeamDungeonTask：55/114/193 房间同族实测 + 真蛇上游移植同框） ──
    MATCH_ROOM_READY_WAIT = 60                      # 等首个匹配队友入房的窗口（秒）
    MATCH_READY_WAIT = 120                          # 等准备页/战斗界面出现的窗口（秒）
    # 本轮战斗链路是否已开启（点中房间「挑战」/准备页/战斗界面），未开启时
    # _wait_battle_result 快速失败不空等单场超时
    _round_entered = False

    def _matched_room_battle(self, match):
        """匹配连战循环（2026-12 人体工学定版）：房主不开打、打完房间散都不再是
        任务失败——退房/回主页后重新匹配，直至 次数/时限/体力 兜底；只有「匹配」
        本身失败（横幅超时/页面异常）才按任务失败收场。游戏机制背书：未开战的
        组队退出无 CD 无惩罚（石距官方口径），同类 OAS 金币妖怪亦「等不满员照常
        开局」。房间存续（打完不散）时直接跟随下一场不重配。
        match：进房手段（零参调用，返回 True=已进匹配房间；内部自做进大厅/选目标/
        点匹配/等横幅），首轮与每次重配都调用——任务入口不再自行匹配。
        NEEDS LIVE：匹配进房后身份（队长/成员）与房间持续时间未实证。"""
        self.count = 1
        self._lock_team()
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self._stamina_recent():
                self._stamina_quit("匹配连战")
                break
            if not self._still_in_room() and not self._rejoin_matched_room(match):
                if getattr(self, '_attempts_exhausted', False):
                    # 匹配被入场幂等否决（大厅角标=今日已打完）：按完成收工
                    # （2026-12 定版收工恒 PASS 口径），标记消费复位
                    self._attempts_exhausted = False
                    self.log_warning("今日次数已用完，匹配收工", notify=True)
                    break
                return False
            if not self._matched_round():
                if self._still_in_room():
                    # 挑战/准备页等不到且房间仍在=房主未开打（本方非队长位）：
                    # 退房重新匹配，不按失败收场（2026-12 定版）
                    self.log_warning("房主未开打（房间仍在），退房重新匹配")
                    self._exit_with_back_confirm(self.box_of_screen(*self.EXIT_CONFIRM_BOX))
                    self.in_home_and_back()
                    continue
                return False
            self.log_info(f"第 {self.count} 次战斗结束 总共{self._attack_total_text} 第 {self.trigger_count} 次战斗")
            self.count += 1
            self.trigger_count += 1
        return self._exit_matched_room()

    def _rejoin_matched_room(self, match):
        """（重新）进匹配房：非首轮先回主页（战斗后落点不定）；匹配失败=任务失败。"""
        if self.count > 1:
            self.log_info("战斗结束后已不在房间，回主页重新匹配")
            self.in_home_and_back()
        return bool(match())

    def _matched_round(self):
        """匹配房间单场。"""
        self._round_entered = False
        if self.count == 1:
            self._wait_matched_teammate()
        if self.wait_click_feature('Challenge_Featrue', threshold=0.7,
                                   box=self.box_of_screen(*self.ROOM_CHALLENGE_BOX),
                                   raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info("点击房间「挑战」")
            self._round_entered = True
        if not self._matched_ready_up(self.MATCH_READY_WAIT):
            # 挑战点了但准备页/战斗界面始终未亮：战斗实际未开始，快速失败
            # 不进 _wait_battle_result 空等整个单场超时（真蛇快速失败同口径）
            self.snapshot('匹配房间-未等到准备页/战斗界面')
            return False
        self._round_entered = True
        if self.count == 1:
            self.log_info("进入检测1")
            self.log_info("检测是否为自动")
        else:
            self.click_green()
        if not self.change_auto():
            self.change_auto()
        return self._wait_battle_result()

    def _wait_matched_teammate(self):
        """等首个匹配队友入房（队友名牌出现即算，御魂房间同族框）；等不到到点后
        照常尝试开局（匹配队列可能只差自己）。"""
        box = self.box_of_screen(*self.TEAM_SLOT_BOXES[0])
        if self.wait_ocr(box=box, time_out=self.MATCH_ROOM_READY_WAIT, raise_if_not_found=False,
                         post_action=lambda: self.sleep(0.5)):
            self.log_info("匹配队友已入房")
            self.sleep(2)
        else:
            self.log_info(f"等待 {self.MATCH_ROOM_READY_WAIT:g} 秒未见队友入房，照常尝试开局")

    def _matched_ready_up(self, wait):
        """等准备页出现并点「准备」→「自动准备」，或战斗界面已亮（妖术|普攻，
        队长开局被锁阵容直进时无准备页）。实现委托基类共享准备链（真蛇同款）；
        准备页按钮实测位置 NEEDS LIVE（模板未命中时「准备」OCR 兜底）。"""
        return self._battle_ready_up(wait, self.READY_BOX, self.AUTO_READY_BOX)

    def _wait_battle_result(self):
        """等待单场结算；战斗链路未开启（挑战/准备都没点到）时不空等单场超时。"""
        if not self._round_entered:
            self.log_warning("匹配战斗未开启（未点到挑战/准备），本轮按失败处理")
            return False
        return super()._wait_battle_result()

    def _exit_matched_room(self):
        """匹配流程收尾：仍在房间则 Back → 确认弹窗，再统一回主页。打满/体力收工=
        任务完成（2026-12 定版）：回主页失败不再把已完成场次翻成 FAIL，恒返回 True
        （下轮任务入口 in_home_and_back 还会再兜一次）。"""
        if self._still_in_room():
            self._exit_with_back_confirm(self.box_of_screen(*self.EXIT_CONFIRM_BOX))
        self.in_home_and_back()
        return True

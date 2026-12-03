"""匹配房间战斗骨架 Mixin（MatchedRoomBattleMixin）：系统匹配进房后的「等队友→开打→结算→散房」循环。

适用场景（2026-12 用户口径）：石距/年兽等通过组队大厅「自动匹配」进入**别人组织的房间**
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

NEEDS LIVE（无实拍、如实标注）：匹配进房后的队长/成员身份与房间持续时间未实证——
「挑战」点不中按成员跟随处理、打完一场房间即散按收工处理，两头都兜住。
"""
import re


class MatchedRoomBattleMixin:
    """匹配房间战斗循环能力（与建队路的 Leader_battle AND 语义完全不同）。

    纯机制 Mixin（不声明配置）；混入类须同时继承 BaseTeamDungeonTask 并混入
    TeamHubNavigator（房间标题判据），见模块文档依赖清单。
    """

    # ── 匹配房间战斗链（55/114/193 房间同族 + 真蛇移植起点） ──
    ROOM_CHALLENGE_BOX = (0.89, 0.78, 1.0, 1.0)     # 房间右下「挑战」（Challenge_Featrue 193 实测 0.965）
    READY_BOX = (0.84, 0.71, 0.99, 0.97)            # 准备页「准备」（真蛇同框移植起点）
    AUTO_READY_BOX = (0.83, 0.57, 0.99, 0.72)       # 准备页「自动准备」（真蛇同框移植起点）
    BATTLE_UI_BOX = (0.02, 0.85, 0.99, 1.0)         # 战斗界面左下技能条（妖术|普攻）
    MATCH_ROOM_READY_WAIT = 60                      # 等首个匹配队友入房的窗口（秒）
    MATCH_READY_WAIT = 120                          # 等准备页/战斗界面出现的窗口（秒）
    # 本轮战斗链路是否已开启（点中房间「挑战」/准备页/战斗界面），未开启时
    # _wait_battle_result 快速失败不空等单场超时
    _round_entered = False

    def _matched_room_battle(self):
        """匹配进房后的战斗循环：等首个队友入房 → 点房间「挑战」（本方为队长位时；
        成员位由队长开局，挑战按钮点不中按成员跟随处理）→ 等准备页/战斗界面 →
        检测自动 → Find_finish 结算，循环直至次数/时限用完，最后退出房间回主页。
        NEEDS LIVE：匹配进房后身份（队长/成员）与房间持续时间未实证。"""
        self.count = 1
        self._lock_team()
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self.count > 1 and not self._still_in_room():
                self.log_info("战斗结束后已不在房间，收工")
                break
            if not self._matched_round():
                return False
            self.log_info(f"第 {self.count} 次战斗结束 总共{self._attack_total_text} 第 {self.trigger_count} 次战斗")
            self.count += 1
            self.trigger_count += 1
        return self._exit_matched_room()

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
        if self._matched_ready_up(self.MATCH_READY_WAIT):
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
        if self.wait_ocr(box=box, time_out=self.MATCH_ROOM_READY_WAIT, raise_if_not_found=False):
            self.log_info("匹配队友已入房")
            self.sleep(2)
        else:
            self.log_info(f"等待 {self.MATCH_ROOM_READY_WAIT:g} 秒未见队友入房，照常尝试开局")

    def _still_in_room(self):
        """房间存活判据：左上「协战队伍」标题（55/114/193 同框实测 conf 1.0）。"""
        return bool(self.ocr(match=re.compile(self.ROOM_TITLE_PATTERN),
                             box=self.box_of_screen(*self.ROOM_TITLE_BOX)))

    def _matched_ready_up(self, wait):
        """等准备页出现并点「准备」→「自动准备」，或战斗界面已亮（妖术|普攻，
        队长开局被锁阵容直进时无准备页）。真蛇同款链路移植；准备页按钮实测位置
        NEEDS LIVE（模板未命中时「准备」OCR 兜底）。"""
        def _entered():
            if self.wait_click_feature('Ready_Ocr', threshold=0.7,
                                       box=self.box_of_screen(*self.READY_BOX),
                                       raise_if_not_found=False, time_out=1.5, after_sleep=0.5):
                self.log_info("已点击「准备」")
                return True
            if self.wait_click_ocr(match=re.compile('准备'), box=self.box_of_screen(*self.READY_BOX),
                                   raise_if_not_found=False, time_out=0.8, after_sleep=0.5):
                self.log_info("已点击「准备」（模板未命中，OCR 兜底）")
                return True
            if self.ocr(match=re.compile('妖术|普攻'), box=self.box_of_screen(*self.BATTLE_UI_BOX)):
                self.log_info("未见准备页，战斗已直接开启")
                return True
            return False

        if not self.wait_until(_entered, time_out=wait, settle_time=0, raise_if_not_found=False,
                               # 准备页/战斗界面整段时间不会出现，post_action 节流轮询
                               post_action=lambda: self.sleep(0.3)):
            self.log_warning(f"{wait:g} 秒内未等到准备页/战斗界面")
            return False
        if self.wait_click_feature('Trueorochi_Auto_Ready', threshold=0.7,
                                   box=self.box_of_screen(*self.AUTO_READY_BOX),
                                   raise_if_not_found=False, time_out=3, after_sleep=0.5):
            self.log_info("已点击「自动准备」")
        return True

    def _wait_battle_result(self):
        """等待单场结算；战斗链路未开启（挑战/准备都没点到）时不空等单场超时。"""
        if not self._round_entered:
            self.log_warning("匹配战斗未开启（未点到挑战/准备），本轮按失败处理")
            return False
        return super()._wait_battle_result()

    def _exit_matched_room(self):
        """匹配流程收尾：仍在房间则 Back → 确认弹窗 → Home_Button，再统一回主页。"""
        if self._still_in_room():
            self._exit_with_back_confirm(self.box_of_screen(*self.EXIT_CONFIRM_BOX))
        return bool(self.in_home_and_back())

import re
import random
import time

from src.tasks.BuffBattleTask import BuffBattleTask


class ExplorationTask(BuffBattleTask):
    # 章节场景左下角「自动轮换」文字的 OCR 搜索框。v55 实测（8 张场景类截图）：旧框 (0.09,0.9,0.2,0.97)
    # 只裁到 211x75px、4 个小字偶尔识别不出（6/8 命中，漏的 2 张每圈白等 10 秒并跳过宝箱领取）；
    # 放宽到此框 8/8 命中、非场景页面零误命中、仅 +3ms
    ROTATION_BOX = (0.06, 0.88, 0.24, 0.99)
    # v86: 连续「点怪后按钮仍在（战斗未开始）」计数——正常一场战斗按钮会在点击后 ~1 秒内消失；
    # 15:17 实测体力耗尽后按钮永远在，旧流程照样 Find_finish 干等 180 秒×N。连续阈值触发留证/推送，
    # 战斗真正开始即清零。
    _entry_fail_streak = 0
    # v88: 探索每日次数上限标记——点怪只弹「该玩法次数已达本日上限，请明天再来！」toast 且
    # 战斗不开（15:41 用户截图实锤）。识别即置位：_entry_give_up 立即生效、循环任务据此收尾。
    # toast 是一闪而过的横幅，每次快速失败都补一次 OCR，多次机会总能抓到。
    # 生命周期同 v85 被挤下线标记的原则：置位后在同进程内保留（同日重复启动不空跑不刷屏），
    # 换日后第一次 run 入口自动清（_humanize_reset 覆写，按置位日期判断）。
    _explore_daily_capped = False
    _explore_daily_capped_day = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.name = "战斗-困难二十八"
        self.default_config.update({
            "UserStatus": "队长",
            "Friend 1": "",
            "FindMode": "好友",
            "Coop Invite": "接受",
            "Humanize": "1,10,25",
            "Evidence Shots": "1",      # v60 留证截图（说明见 BaseOmjTask.snapshot）
            "Swipe Mode": "后台消息",    # v60j 回到后台消息默认（11-30 那次「拖不动」其实没触发到滑动），同日用户实测可以拖动；说明见 BaseOmjTask.swipe
        })
        self.config_description.update({
            "UserStatus": "队伍角色：队长创建的队伍，队员加入队伍，单人独自挑战。",
            "Friend 1": "邀请几位就填几位，不邀请请不要填写",
            "Lock Team Enable":"困28的锁阵容为自动轮换，在使用之前请务必设置好自动轮换，任务会自动打开",
            "Coop Invite": "协助悬赏封印邀请弹窗：自动接受或拒绝（每次点击/滑动前自动检测）",
            "Humanize": "伪装人类（时间制）：每隔下限~上限分钟随机摸鱼/休息一次，与战斗快慢无关，如 1,10,25（1开启 0关闭）",
            "Evidence Shots": "留证截图：在说不清画面长什么样的节点自动把当前画面存到 screenshots/evidence/（1 开启 0 关闭）",
            "Swipe Mode": "滑动方式：后台消息（默认）=用窗口消息滑动，不占鼠标；真实鼠标=用光标拖动，会抢占鼠标"
                          "——2026-11-30 真机实测后台消息可以正常拖动；若某天发现该滑动的地方没动，改回「真实鼠标」",
        })
        self.config_type.update({
            "UserStatus": {
                "type": "drop_down",
                "options": ["队长", "队员", "单人"],
            },
            "FindMode": {
                "type": "drop_down",
                "options": ["好友", "跨区", "寮友"],
            },
            "Coop Invite": {
                "type": "drop_down",
                "options": ["接受", "拒绝"],
            },
            "Swipe Mode": {
                "type": "drop_down",
                "options": ["真实鼠标", "后台消息"],
            },
        })
    def run(self):
        self._humanize_reset()  # v55: 界面启动不经 run_safe，圈间休息时钟必须在 run 入口重置（见 ExploreRaidLoopTask.run）
        t0 = time.time()
        try:
            return self._run_impl()
        finally:
            self.close_buff_after_task()
            self.log_summary(t0, "探索小结")  # v60 运行小结

    def _run_impl(self):
        self.in_home_and_back()
        if self.config["Preset Enable"]:
            self.group, self.team = self._parse_preset(self.config["Preset Team"])
            self.SwitchSoul_by_num(self.group, self.team)

        if self.config["UserStatus"] == "队长":
            if not self.Exploration_page():
                self.log_warning("Exploration_page 失败")
                return False
            if not self.Leader_page():
                self.log_warning("Leader_page 失败")
                return False
            if not self.Invitation():
                self.log_warning("Invitation 失败")
                return False
            if not self.Leader_battle():
                return False
            return True

        elif self.config["UserStatus"] == "单人":
            if not self.Exploration_page():
                self.log_warning("Exploration_page 失败")
                return False
            self.Alone_battle()
            return True

        else:  # 队员
            if not self.click_explore_entrance(time_out=6):  # v50: 狐栖归处皮肤下 Home_Explore 模板永远不中（v33/v44 的跨皮肤单一实现）
                self.log_warning("找不到探索 Home_Sign")

            if self.open_buff(self.config.get("Buff Enable", [])):
                self.log_info("open buff")
            else:
                self.log_info("not open buff")

            self.log_info("进入战斗")
            if self.Member_battle():
                return True
            else:
                return False

    def Exploration_page(self, open_buff=True, hard=True):
        """主页 → 探索大地图（可开加成）→ 点「二十八」进章节详情页；hard=True 再点左栏「困难」选中难度页签。
        ⚠️ 两种情况结束时画面都在**章节详情页**——点「困难」不进场景。进章节场景靠右下角「探索」按钮，
        由 Alone_battle 每圈开头的导航去点（真实日志：alone_battle 开局 2 秒即点到「探索」）。
        hard=False 连「困难」都不点，改用右下角「探索」按钮确认详情页已落定：右上角突破券 HUD 只在
        探索大地图/详情页可见，章节场景里没有（26 张真实截图普查：场景内 7 张全无 x/30）。
        （v51~v54 的参数名 enter / 方法名 enter_chapter_scene 暗示"进了场景"，是误判，v55 更正命名）"""
        self.into_explore()
        # 循环任务（ExploreRaidLoopTask）决策导航传 open_buff=False：只进详情页读突破券，
        # 加成按圈开关由外层编排控制（open_buff 的底栏守卫只在探索大地图成立）
        if open_buff:
            if self.open_buff(self.config.get("Buff Enable", [])):
                self.log_info("open buff")
            else:
                self.log_info("not open buff")
        if not (text := self.ocr_and_click(['二十八'], 1, box=self.box_of_screen(0.82, 0.62, 0.92, 0.68))):
            self.log_info(f"OCR: {text}")
            self.log_info('找不到二十八')
        if not hard:
            # 右下角「探索」按钮 = 详情页已落定
            return bool(self.wait_ocr(match=re.compile("探索"), time_out=6,
                                      box=self.box_of_screen(0.68, 0.79, 0.93, 0.94), raise_if_not_found=False))
        return self.select_hard_mode()

    def enter_chapter_scene(self):
        """章节详情页 → 点右下角「探索」进入章节场景（与 Alone_battle 每圈开头的导航同一步）。"""
        hit = self.wait_ocr(match=re.compile("探索"), time_out=6,
                            box=self.box_of_screen(0.68, 0.79, 0.93, 0.94), raise_if_not_found=False)
        if not hit:
            self.log_info('找不到探索按钮（不在章节详情页）')
            return False
        self.click_box(hit[0], after_sleep=0.5)
        return True

    def select_hard_mode(self):
        """章节详情页 → 点左栏「困难」选中困难难度页签。画面仍在详情页（v55 前误名为 enter_chapter_scene）。"""
        if text := self.ocr_and_click(['困难'], 1, box=self.box_of_screen(0.01, 0.25, 0.13, 0.51)):
            return True
        self.log_info('找不到困难')
        return False

    def Leader_page(self):
        if not (text:=self.ocr_and_click(['组队'],1,box=self.box_of_screen(0.68, 0.79, 0.93, 0.94))):
            self.log_info(f"OCR: {text}")
            self.log_info('找不到组队')


        if text:=self.ocr_and_click(['不公开','仅邀请',],box=self.box_of_screen(0.3457, 0.5653, 0.5074, 0.6243)):
            self.log_info(f"OCR: {text}")
            self.click_relative(0.68,0.80,after_sleep=1)
        if text:=self.ocr_and_click('创建',box=self.box_of_screen(0.45, 0.68, 0.55, 0.74)):#困28创建
            self.log_info(f"OCR: {text}")
            self.click_relative(0.68,0.80,after_sleep=1)
            return True
        else:
            return False
        

    
    def Invitation(self):#完成了 应该从点击挑战开始重新思考
        if text := self.wait_ocr(['协战', '队伍'],
                                  box=self.box_of_screen(0, 0, 0.17, 0.1), time_out=6,):
            self.log_info(f"OCR: {text}")
        if self._invite_one(self.config["Friend 1"], (0.83, 0.34), (0.73, 0.09, 0.94, 0.24),
                            findmode=self.config.get("FindMode"),base_tabs=["好友", "跨区", "寮友"]):
            return True
        return False  # v47: 显式失败（此前隐式 None，靠调用方 falsy 判定碰巧成立）

    # ---------- 探索共用流程（v42：队长/队员/单人三份拷贝的收敛） ----------
    # 三份 final_battle 的宝箱收尾、两份 seek_target 合并扫描、两份 battle 曾各自复制，
    # v36~v40 期间多次漏改拷贝（v39 事故根因），统一抽到这里；模式差异只留参数与调用点。

    def _explore_scan(self):
        """合并扫描：一次同框扫描 Boss 与普通怪，Boss 优先（v36 用户提案）。
        原先 wait_until 轮询里 pre_action=battle 扫普通怪(2s)+condition=final_battle 扫 Boss(3s)
        两次独立扫描各带门禁开销，无目标时每轮白耗 2~3s；现在单次扫描分流。
        特征匹配框带 name（FeatureSet Box 第 6 构造参），可区分命中。返回 'boss'/'monster'/None。"""
        boxes = self.find_feature(['Exploration_Final_Battle', 'Exploration_Battle'],
                                  threshold=0.7,
                                  box=self.box_of_screen(0.16, 0.22, 1.0, 0.88))
        if not boxes:
            return None
        return 'boss' if any(b.name == 'Exploration_Final_Battle' for b in boxes) else 'monster'

    def _claim_sweep_chests(self):
        """Boss 战后统一等待：交替扫描小纸人宝箱（模板识别）与落地页特征（探索/二十八），
        谁先出现处理谁，互不阻塞；宝箱全部领取后场景自动退出，交给外层导航。"""
        chest_count = 0
        deadline = time.time() + 8
        while time.time() < deadline and chest_count < 4:
            chest = self.find_one('Exploration_Finish_Treasure', threshold=0.7,
                                  box=self.box_of_screen(0.16, 0.22, 1.0, 0.88))
            if chest:
                chest_count += 1
                self.log_info(f"点击小纸人清扫奖励（第 {chest_count} 个）")
                self.click(chest, after_sleep=random.uniform(0.8, 1.4))
                continue
            if self.ocr(match=re.compile('探索|二十八'),
                        box=self.box_of_screen(0.68, 0.62, 0.93, 0.94)):
                break
            # Boss 掉落/清扫奖励的「获得奖励」卷轴偶尔弹出并挡住后续流程，不点会一直停在
            # 章节场景空转到超时（落地页不出现）。点左上空白区关闭（v34/v35 修复，参考 DailyTask）
            if self.ocr(match=re.compile('获得奖励'),
                        box=self.box_of_screen(0.35, 0.25, 0.65, 0.42)):
                self.log_info("关闭获得奖励卷轴")
                self.click_relative(0.2, 0.2, after_sleep=0.5)
                continue
            self.sleep(0.4)

    def _explore_final_battle(self):
        """打 Boss 战并领完小纸人奖励。三模式共用（v42 对齐）：
        - 阈值与合并扫描一致（0.7）：合并扫描 0.7 命中而此处更高阈值漏掉会干等/无限循环（队员原 0.9）；
        - 战败/超时返回 False，调用方保持 boss_done=False 继续扫描（单人路径原先忽略战败结果，
          会把没打死的 Boss 误标成本圈完成，v42 对齐队长的 res 检查）。"""
        if not self.wait_click_feature('Exploration_Final_Battle', threshold=0.7,
                                       box=self.box_of_screen(0.16, 0.22, 1.0, 0.88),
                                       raise_if_not_found=False, time_out=3, after_sleep=2):
            return False
        res = self.Find_finish(self.BattleTime)
        if res == 2:
            self.log_warning("战斗失败！！")
            return False
        elif res == 3:
            self.log_warning("战斗超时！！")
            return False
        self.log_info(f"第 {self.count} 次战斗结束 总共{self._attack_total_text} 第 {self.trigger_count} 次战斗")
        self.log_info("最后一次战斗结束")
        self.count += 1
        self.trigger_count += 1
        self.sleep(random.uniform(1.2, 2.2))  # 等战斗结算窗口关闭
        self._claim_sweep_chests()
        return True

    def _explore_battle_once(self, after_win_sleep):
        """点普通怪打一场（没点中则滑动找怪）。after_win_sleep=胜后停顿：
        队长模式传 3（sleep(3) 等队友），单人传 0.3-0.5s 只等场景回落（v37）。
        v79：同框多怪时随机选一个点——原先 wait_click_feature 恒点第一个命中（实测总是
        最右侧那只，用户要求随机化）；Boss 优先在 _explore_scan 分流，不受影响。"""
        target = None
        deadline = time.time() + 2
        while target is None and time.time() < deadline:
            cands = self.find_feature('Exploration_Battle', threshold=0.7,
                                      box=self.box_of_screen(0.16, 0.22, 1.0, 0.88))
            if cands:
                target = random.choice(cands)
            else:
                self.sleep(0.2)
        if target is not None:
            self.click(target, after_sleep=0.5)
            # 注：点怪后这 2 秒是"按钮还在就补点"。它几乎每次都等满（真实日志 276/276 场），看似空等，
            # 但与战斗开场动画重叠（点怪→胜利横幅 ≈8.3 秒），不在关键路径上——v56 仿真证实改短它并不省时间，
            # 所以保持原样，不要"修"它（v79 只把"补点谁"也随机化，节奏不变）
            still = None
            deadline2 = time.time() + 2
            while time.time() < deadline2:
                still = self.find_feature('Exploration_Battle', threshold=0.7,
                                          box=self.box_of_screen(0.16, 0.22, 1.0, 0.88))
                if still:
                    break
                self.sleep(0.1)
            if still:
                self.click(random.choice(still), after_sleep=0.5)
                self.log_info("第一次没点到")
            else:
                self.log_info("第一次点到")
            # v86（用户提案）：进入战斗前确认「按钮真的消失=战斗真的开始」。正常场按钮 ~1 秒内消失；
            # 15:17 实测体力耗尽后按钮一直在，旧流程照样 Find_finish 干等 180 秒×N。仍在 → 快速失败：
            # 不计战斗数、不进 Find_finish，连续多次则留证+识别体力提示+推送，交回扫描循环换目标
            entry_ok = False
            deadline3 = time.time() + 2
            while time.time() < deadline3:
                if not self.find_feature('Exploration_Battle', threshold=0.7,
                                         box=self.box_of_screen(0.16, 0.22, 1.0, 0.88)):
                    entry_ok = True
                    break
                self.sleep(0.2)
            if not entry_ok:
                self._entry_fail_streak += 1
                self.log_warning(f"点怪后按钮仍在（战斗未开始，连续第 {self._entry_fail_streak} 次），跳过本场等待")
                if self._entry_fail_streak in (3, 8, 20, 40):
                    self.snapshot("点怪未进战斗")
                # v89/v91: toast+体力合并成一次 OCR（并集框+组合正则按文本分类）。v91: 判定到
                # 失败已距首次点击 ~4 秒、补点（t≈2s）触发的 toast 只剩尾巴——再点一次按钮刷新
                # toast，探测必然对着新鲜横幅（弹窗挡住时点击无效也无害；体力弹窗持久照常识别）
                self.click(target, after_sleep=0.4)
                reason = self._explore_block_reason(time_out=1.5)
                if reason == 'cap':
                    self._mark_explore_daily_capped()
                elif reason == 'stamina':
                    self.log_warning("识别到体力不足提示：探索无法继续战斗，请恢复体力后重试",
                                     notify=True, screenshot=True)
                if self._entry_fail_streak == 5:
                    self.log_warning("连续 5 次点怪未进战斗（可能有弹窗挡住或体力耗尽），转入空扫描兜底链",
                                     notify=True, screenshot=True)
                return
            self._entry_fail_streak = 0
            self.log_info("进入战斗")
            if self.count == 1:
                self.log_info("检测是否为自动")
                self.change_auto(self.green, self.GreenNum)
            self.Find_finish(self.BattleTime)
            self.log_info(
                f"第 {self.count} 次战斗结束 总共{self._attack_total_text} 第 {self.trigger_count} 次战斗")
            self.count += 1
            self.trigger_count += 1
            self.sleep(after_win_sleep)
        else:
            self._swipe(0.82, 0.45, 0.28, 0.45, 0.5)  # 大距离滑动找怪
            self.sleep(random.uniform(0.2, 0.4))  # 只等滑动动画落定，别久停（v35，上游此处 sleep(1)）
            self.log_info("移动")

    def _empty_scan_fallback(self):
        """空扫描兜底阶梯（v39/v40）：
        ① Boss 可能已被误按普通战斗击杀（两类按钮形似）：先清残留小纸人清扫奖励——
           不清完奖励场景不会自动退出，落地页检测会永远等不到（v40，用户指出）；
        ② 落地页：本圈 Boss 死后场景自动退出，出现探索/二十八即本圈完成（v39）；
        ③ 首次空扫描原地等一拍（第 3 怪死后 Boss 在原地延迟生成，立刻滑走会把视图滑过 Boss），
           之后大距离滑动找怪。
        返回 'landing'=本圈完成（调用方置 boss_done），None=继续轮询。"""
        chest = self.find_one('Exploration_Finish_Treasure', threshold=0.7,
                              box=self.box_of_screen(0.16, 0.22, 1.0, 0.88))
        if chest:
            self.log_info("清扫残留小纸人奖励")
            self.click(chest, after_sleep=random.uniform(0.8, 1.4))
            # 点宝箱可能弹「获得奖励」卷轴，点左上空白区关闭（参考 DailyTask 已有实现）
            if self.ocr(match=re.compile('获得奖励'),
                        box=self.box_of_screen(0.35, 0.25, 0.65, 0.42)):
                self.click_relative(0.2, 0.2, after_sleep=0.5)
                self.log_info("关闭获得奖励卷轴")
            return None
        if self.ocr(match=re.compile('探索|二十八'),
                    box=self.box_of_screen(0.68, 0.62, 0.93, 0.94)):
            return 'landing'
        self._empty_scans += 1
        if self._empty_scans == 1:
            self.log_info("等待目标出现")
            # v56: 原先盲等 1.2 秒再由外层重扫。改为这 1.2 秒里持续扫（每帧一次），目标一出现立刻交回外层；
            # 满 1.2 秒仍没有才让外层走下面的滑动。「先不滑动」这一点不变——Boss 在原地延迟生成，
            # 扫到就走不会滑过它；结算后地图晚回来半秒也不再白付一轮 1.6 秒的代价
            self.wait_until(lambda: self._explore_scan() is not None, time_out=1.2, settle_time=0,
                            raise_if_not_found=False)
            return None
        self._swipe(0.82, 0.45, 0.28, 0.45, 0.5)  # 大距离滑动找怪
        self.sleep(random.uniform(0.2, 0.4))  # 只等滑动动画落定，别久停（v35，上游此处 sleep(1)）
        self.log_info("移动")
        return None

    def _explore_block_reason(self, time_out=1):
        """v89/v91: 一次 OCR 同时识别「点不动」的两类提示（合并扫描，v60w 读票合一同一先例）：
        'cap'=「该玩法次数已达本日上限，请明天再来！」toast（15:41 用户截图实测 x0.32~0.69 /
        y0.315~0.35）；'stamina'=体力不足弹窗（v86 估计框 0.25,0.30-0.75,0.70）。两框并集
        (0.12,0.18,0.78,0.70)，两段都是大字横幅/居中弹窗，整词正则把上方滚动活动横幅挡在外面。
        不做并行小框扫描：框架 ocr() 走同一 OCR 会话+同一帧截图，线程并行只在引擎锁上排队，
        合并单框才是这里的省法。返回 'cap'/'stamina'/None。"""
        hits = self.ocr(match=re.compile('本日上限|次数已达|体力不足|恢复体力|体力不够'),
                        box=self.box_of_screen(0.12, 0.18, 0.78, 0.70),
                        raise_if_not_found=False, time_out=time_out)
        if not hits:
            return None
        text = ''.join(b.name for b in hits)
        return 'cap' if ('本日上限' in text or '次数已达' in text) else 'stamina'

    def _mark_explore_daily_capped(self):
        """v88/v89: 置每日上限标记 + 推送留证。幂等：已置位时静默（重复识别不重复推）。
        生命周期：同日保留（_entry_give_up 立即生效、重复启动不空跑）、换日由 _humanize_reset 清。"""
        first = not getattr(self, '_explore_daily_capped', False)
        self._explore_daily_capped = True
        self._explore_daily_capped_day = time.strftime('%Y-%m-%d')
        if first:
            self.log_warning("识别到「该玩法次数已达本日上限」：探索今日已到上限，任务将结束",
                             notify=True, screenshot=True)

    def _humanize_reset(self):
        super()._humanize_reset()
        # v88: 上限标记换日自动清——同日重复启动保留标记（当天确实还打着上限，不空跑不刷屏）；
        # 跨日残留（进程没重启跑到第二天）在第一次 run 入口清掉。游戏日 05:00 换、这里按自然日
        # 判，临界时段最多多试一轮重新识别 toast，自愈。
        if getattr(self, '_explore_daily_capped', False):
            if getattr(self, '_explore_daily_capped_day', None) != time.strftime('%Y-%m-%d'):
                self._explore_daily_capped = False
                self._explore_daily_capped_day = None
                self.log_info("新的一天，清除探索每日次数上限标记")

    def _entry_give_up(self):
        """v86/v87（用户定案：多次点击都没进入就应该停止）：连续 5 次「点怪未进战斗」→ 放弃本场
        等待。真开始一场战斗就会清零，所以只有持续进不去（体力耗尽/弹窗挡住）才会触发。
        v88: 每日次数上限 toast 一旦识别，立即放弃（当天不会再恢复，等多久都没用）。"""
        if getattr(self, '_explore_daily_capped', False):
            return True
        return getattr(self, '_entry_fail_streak', 0) >= 5

    def _seek_explore_target(self, battle):
        """wait_until 的 pre_action：合并扫描分流 Boss/普通怪/空扫描（队长与单人共用，v36）。
        状态在实例属性 self._boss_done / self._empty_scans；v38 教训：boss_done 必须每圈重置，
        重置语句在两个调用方循环体的第一句。"""
        kind = self._explore_scan()
        if kind is None:
            if self._empty_scan_fallback() == 'landing':
                self._boss_done = True
            return
        self._empty_scans = 0
        if kind == 'boss':
            if self._explore_final_battle():
                self._boss_done = True
            return
        battle()

    def Leader_battle(self):
        self.log_info("进入leader_battle")
        self.count = 1
        self._boss_done = False
        self._empty_scans = 0

        def battle():
            # 队长胜后 sleep(3) 等队友（单人模式为 0.3-0.5s，见 _explore_battle_once 注释）
            self._explore_battle_once(3)

        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            self._boss_done = False  # v38 关键修复：每圈重置（同单人模式）
            self.handle_coop_invite()
            # v44: Friend 1 留空时 re.compile('') 会匹配任意文本（队友名区域任何字都会误判
            # 「队友进入战斗」并乱点挑战），未配置直接跳过等待
            if self.config["Friend 1"] and self.wait_ocr(match=re.compile(self.config["Friend 1"]),
                             time_out=30,
                             raise_if_not_found=False,
                             box=self.box_of_screen(0.73, 0.09, 0.94, 0.24)):
                self.sleep(1)
                self.log_info("队友进入战斗")
                self.click_relative(0.95,0.90,after_sleep=0.5)
                self.log_info("点击挑战进入battle")
            if self.wait_ocr(match=re.compile('轮换'),
                            box=self.box_of_screen(*self.ROTATION_BOX), time_out=10):
                self.sleep(1)
                self.log_info("进入战斗页面")
            if self.count == 1:
                if self.calculate_color_percentage({"b": (200, 255), "g": (200, 255), "r": (200, 255)},
                                                box=self.box_of_screen(0.09, 0.92, 0.11, 0.95)) > 0.2:
                    self.log_info("自动轮换已经开启")
                else:
                    self.click_relative(0.1,0.93,after_sleep=0.5)
                    self.log_info("打开自动轮换")
            for _ in range(2):
                battle()
            if not self.wait_until(
                    lambda: self._boss_done or self._entry_give_up(),
                    time_out=600, settle_time=0,
                    pre_action=lambda: self._seek_explore_target(battle),
                    raise_if_not_found=False,
            ):
                return False
            if self._entry_give_up():
                # v87（用户定案：多次点击都没进入就应该停止）：本阶段提前失败，不再干等 600 秒超时；
                # 主循环按既有「探索连续失败 3 次即中止+通知」收场
                if getattr(self, '_explore_daily_capped', False):
                    self.log_info("探索今日次数已达上限，本阶段结束")  # v88: 上限不算失败，循环任务据此收尾
                else:
                    self.log_warning("连续点怪未进战斗，本阶段提前结束")
                return False

            if self.wait_click_feature('Back', threshold=0.7,
                                                box=self.B('Back'),
                                                raise_if_not_found=False, time_out=4, after_sleep=1):
                self.log_info("找到Back")
                self.ocr_and_click("确认", 1, box=self.box_of_screen(0.53, 0.5, 0.68, 0.62))
            else:
                self.log_warning("找不到Back")

            if self.AttackNumber <= 0 or self.count <= self.AttackNumber:
                if self.ocr_and_click(["邀请","继续"],box=self.box_of_screen(0.34, 0.39, 0.67, 0.66)):
                    self.ocr_and_click("确定",box=self.box_of_screen(0.34, 0.39, 0.67, 0.66))
                else:
                    break
        if self.ocr_and_click("取消",box=self.box_of_screen(0.33, 0.55, 0.48, 0.66)):
            self.Back_Home()
            return True
        else:
            return False

    def Member_battle(self):

        def battle():
            self.log_info("进入battle")
            res = self.Find_finish(self.BattleTime)
            if res == 1:
                self.log_info(
                    f"第 {self.count} 次战斗结束 总共{self._attack_total_text} 第 {self.trigger_count} 次战斗")
                self.count += 1
                self.trigger_count += 1
                return True
            elif res == 2:
                self.log_warning("战斗失败！！")
                return False
            elif res == 3:
                self.log_warning("战斗超时！！")
                return False

        self.count = 1
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            self.handle_coop_invite()
            self.log_info("等待邀请")
            if self.wait_click_feature('Invitation_Confirm', threshold=0.7,
                                       box=self.B('Invitation_Confirm'),
                                       raise_if_not_found=False, time_out=300, after_sleep=1):
                self.log_info("进入组队页面")
                if self.wait_ocr(match=re.compile('轮换'),
                                 box=self.box_of_screen(*self.ROTATION_BOX), time_out=30):
                    self.log_info("进入战斗页面")
                if self.count == 1:
                    if self.calculate_color_percentage({"b": (200, 255), "g": (200, 255), "r": (200, 255)},
                                                       box=self.box_of_screen(0.09, 0.92, 0.11, 0.95)) > 0.2:
                        self.log_info("自动轮换已经开启")
                    else:
                        self.click_relative(0.1, 0.93, after_sleep=0.5)
                        self.log_info("打开自动轮换")

                for _ in range(2):
                    if not battle():
                        return False
                # Boss 检测/宝箱收尾与队长/单人共用 _explore_final_battle（v42 对齐：队员原
                # 0.9 阈值漏检 Boss 会干等 600s；队员跟随队长进战不自行导航，故不用
                # 合并扫描与空扫描滑动阶梯，仍保持「pre_action=battle 等战、condition 扫 Boss」轮询）
                if not self.wait_until(self._explore_final_battle,
                                       time_out=600, settle_time=0,
                                       pre_action=battle,
                                       raise_if_not_found=False,
                                       ):
                    return False
                if self.wait_click_feature('Back', threshold=0.7,
                                           box=self.B('Back'),
                                           raise_if_not_found=False, time_out=4, after_sleep=1):
                    self.log_info("找到Back")
                    self.wait_click_ocr(match=re.compile("确认"),
                                        time_out=3,
                                        box=self.box_of_screen(0.53, 0.5, 0.68, 0.62),
                                        raise_if_not_found=False,)
                else:
                    self.log_warning("找不到Back")
            else:
                self.log_warning("等待邀请超时")
                return False
        if self.Back_Home():
            return True
        else:
            return False

    def Alone_battle(self, laps=None, stop_when=None):
        #当没有发现任何宝物的时候 直接就返回到探索页面 发现宝物也是回到探索页面

        self.log_info("进入alone_battle")
        self.count = 1
        self._boss_done = False
        self._empty_scans = 0

        def battle():
            # 单人胜后只等场景回落（v37 压短；上游 sleep(3) 是等队友，队长模式仍用 3）
            self._explore_battle_once(random.uniform(0.3, 0.5))

        # laps=None 沿用 AttackNumber 场数（独立任务历史契约：count 每场 +1，见
        # _explore_battle_once/_explore_final_battle）；laps=N 是**真圈数**（每圈≈4场：
        # 3 普通怪+Boss）——v47 修正：旧实现把 N 当场数，循环任务 EXPLORE_MAX_LAPS=12
        # 实际 ~3 圈就兜底收圈，「票满停圈」永远轮不到（票 0→27 需 ~27 圈）
        max_laps = self.AttackNumber if laps is None else laps
        lap = 0
        while True:
            if laps is None:
                if (max_laps > 0 and self.count > max_laps) or self._time_up():
                    break  # 独立任务：AttackNumber 场数打满收尾（v60r 起 0/留空=不限次数）；挑战时限到点同样收尾（谁先到谁停）
            elif lap >= max_laps:
                # 困28突破循环：到圈数上限回主页轮换一段（刻意的章节轮换，也兜票数 OCR 失效的底）
                self.log_info(f"探索连打满 {max_laps} 圈，回庭院轮换一段，收圈")
                break
            lap += 1
            self._boss_done = False  # v38 关键修复：每圈重置，否则第 2 圈 tail 读到上一圈的 True 瞬间退出，Boss 未打就走回主页
            self.remember_frame()     # v60 留证：圈边界留一帧
            self.handle_coop_invite()
            self.sleep(random.uniform(0.8, 1.4))
            # 场景自动退出后可能停在章节详情页（右下角「探索」）或探索大地图（右侧「第二十八章」），
            # 一次合并匹配避免在落错页面上空等超时（大地图没有「探索」按钮，旧逻辑会白等6秒）
            hit = self.wait_ocr(match=re.compile('探索|二十八'), time_out=6,
                                box=self.box_of_screen(0.68, 0.62, 0.93, 0.94),
                                raise_if_not_found=False)
            # 详情页左上角也有「第二十八章」标题（不在搜索框内），保险起见仍显式优先右下角「探索」
            # 注意：框架 wait_ocr 超时返回 None 而非空列表（TaskExecutor.wait_condition return None），
            # 直接迭代会 TypeError 当场崩溃——曾导致任务在第 36/100 战异常终止（v32 修复）
            target = None
            if hit:
                target = next((b for b in hit if '探索' in b.name), hit[0])
            scene_btn = None
            if target is not None and '二十八' in target.name:
                # v60x：大地图落位只走到详情页为止（点「第二十八章」）——圈边界检查必须在详情页做：
                # 大地图右上角没有突破券 x/30（2026-11-30 实测 14 分钟：详情页落位 5 次全部读到
                # 22→25，大地图落位 6 次全部读不到 → 静默跳过检查 → 票满 27+ 还白打 5 圈，
                # 用户眼看 ≥27 却等不来收圈）
                self.log_info('回到探索页面 困二十八')
                self.click_box(target, after_sleep=1)
                hit = self.wait_ocr(match=re.compile('探索'), time_out=6,
                                    box=self.box_of_screen(0.68, 0.79, 0.93, 0.94),
                                    raise_if_not_found=False)
                scene_btn = hit[0] if hit else None
            elif target is not None:
                scene_btn = target  # 已在详情页，右下角就是进场景的「探索」
            elif self.Back_Home():
                self.Exploration_page()
                hit = self.wait_ocr(match=re.compile('探索'), time_out=6,
                                    box=self.box_of_screen(0.68, 0.79, 0.93, 0.94),
                                    raise_if_not_found=False)
                scene_btn = hit[0] if hit else None
            else:
                return False
            # v45: 圈边界外接停止条件 / v60x：检查在详情页落位之后、点「探索」进场景之前执行——
            # 每圈边界都在同一张「右上角 x/30 可读」的画面上判断（v60w「开局读票=首圈边界这一次」
            # 的合并不变：开局的第一查就在这里）。困28突破循环传「票满或时间将尽」实现满票自动停
            if stop_when is not None and stop_when():
                self.log_info("探索连打停止条件触发（票满或时间将尽），提前收圈")
                break
            if scene_btn is not None:
                self.click_box(scene_btn, after_sleep=0.5)
                self.log_info('点击探索')
            # v91（用户澄清转场机制：上限被拒=点「探索」后**跳出到地图页**+toast，15:41 截图即
            # 大地图+toast；toast 要等转场动画放完才渲染）——v89 的点击后单次探测可能撞在转场
            # 上漏掉，漏了要等下一圈。改为 3 秒双信号轮询：①toast 紧框（命中=上限：置标记，
            # 本阶段立即失败，循环任务按 v88 干净收尾）；②「轮换」紧框出现=场景开了（正常，
            # 立即退出轮询，正常路径耗时与原单次等待基本持平）。两个紧框不合并（v67：大框
            # det 漏小字）。都没等到（加载慢）→ 交回原 10 秒轮换等待兜底，行为与旧版一致。
            scene_opened = False
            poll_deadline = time.time() + 3
            while time.time() < poll_deadline:
                if self._explore_block_reason(time_out=0.3) == 'cap':
                    self._mark_explore_daily_capped()
                    self.log_info("探索今日次数已达上限，本阶段结束")
                    return False
                if self.ocr(match=re.compile('轮换'),
                            box=self.box_of_screen(*self.ROTATION_BOX),
                            raise_if_not_found=False, time_out=0.3):
                    scene_opened = True
                    break
                self.sleep(0.15)
            if not scene_opened:
                scene_opened = bool(self.wait_ocr(match=re.compile('轮换'),
                                                  box=self.box_of_screen(*self.ROTATION_BOX),
                                                  time_out=10, raise_if_not_found=False))
            if scene_opened:
                self.sleep(1)
                self.log_info("进入战斗页面")
                self._claim_explore_chest()
            if self.count == 1:
                if self.calculate_color_percentage({"b": (200, 255), "g": (200, 255), "r": (200, 255)},
                                                   box=self.box_of_screen(0.09, 0.92, 0.11, 0.95)) > 0.2:
                    self.log_info("自动轮换已经开启")
                else:
                    self.click_relative(0.1, 0.93, after_sleep=0.5)
                    self.log_info("打开自动轮换")
            for _ in range(3):
                battle()
            if not self.wait_until(
                    lambda: self._boss_done or self._entry_give_up(),
                    time_out=600, settle_time=0,
                    pre_action=lambda: self._seek_explore_target(battle),
                    raise_if_not_found=False,
            ):
                return False
            if self._entry_give_up():
                # v87（用户定案：多次点击都没进入就应该停止）：本阶段提前失败，不再干等 600 秒超时；
                # 主循环按既有「探索连续失败 3 次即中止+通知」收场
                if getattr(self, '_explore_daily_capped', False):
                    self.log_info("探索今日次数已达上限，本阶段结束")  # v88: 上限不算失败，循环任务据此收尾
                else:
                    self.log_warning("连续点怪未进战斗，本阶段提前结束")
                return False
            # v48: 圈间休息改时间制（Humanize 到期才休，与圈数/战斗快慢无关）——每圈结束回到
            # 章节页是天然停顿点；队长/队员模式不加（队友会干等），只放单人圈流程里
            self._grind_rest("连续刷困28")
            # Boss 战后领取完小纸人奖励，场景会自动退出，无需手动点击左上角关闭

        # v44: 终圈退出尽力而为——「取消」OCR 在全量历史日志中 0 次命中（单人圈结束不存在该弹窗），
        # 原失败路径 return False 会让独立任务误报失败、困28突破循环把已完成的圈计为失败连续中止；
        # 改为尽力点取消（弹窗真出现时仍会关）→ 无条件 Back_Home（内部自带弹窗/循环兜底）→ True。
        # v60w：等待 2s→1s——纯防御扫描，历史 0 命中；真弹窗在结束瞬间即渲染，1 秒首轮必中
        if self.ocr_and_click("取消", box=self.box_of_screen(0.33, 0.55, 0.48, 0.66), time_out=1):
            self.log_info("关闭章节结算弹窗")
        self.Back_Home()
        return True

    def _claim_explore_chest(self):
        """领取左下角「宝箱」入口的探索宝箱（章节场景/章节详情/世界地图入口均可领）。
        图标上的倒计时是剩余可领时间，到 0 过期消失，所以图标在即可点击领取，
        点击后自动领取并弹出奖励页面，需要关闭。"""
        results = self.wait_ocr(match=re.compile('宝箱'), box=self.box_of_screen(0.0, 0.60, 0.30, 1.0),
                                time_out=1, raise_if_not_found=False)
        if not results:
            return False
        r = results[0]
        h, w = self.frame.shape[:2]
        self.log_info("探索宝箱可领取，点击")
        self.click_relative((r.x + r.width / 2) / w, max((r.y - int(r.height * 3.0)) / h, 0.02), after_sleep=1.2)
        # 关闭奖励页面：一次合并匹配领奖按钮（最多等2s，奖励动画展开需要时间，1.5s 曾超时走错兜底）；
        # 没有按钮则点一次屏幕中央收尾（领取后的页面点击任意处关闭）
        btn = self.wait_ocr(match=re.compile("开心收下|确定|领取"), box=self.box_of_screen(0.30, 0.35, 0.70, 0.88),
                            time_out=2.0, raise_if_not_found=False)
        if btn:
            self.click_box(btn[0], after_sleep=0.5)
            self.log_info("点击领奖按钮关闭宝箱奖励页面")
        else:
            # 参考 DailyTask 礼包屋「获得奖励」已有实现：点 (0.2,0.2) 空白区关闭；
            # 屏幕中心是奖励物品图标，点它会弹出物品详情弹窗（v35 修正）
            self.click_relative(0.2, 0.2, after_sleep=0.5)
            self.log_info("点击空白区关闭宝箱奖励页面")
        return True



        
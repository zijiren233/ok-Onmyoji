import random
import re
import time

from src.tasks.BaseBattleTask import BaseBattleTask


class UberBossTask(BaseBattleTask):
    COUNT_DRIVEN = False   # 按活动票数驱动，隐藏基类中的「挑战时限」配置项
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
超鬼王活动爬塔：按配置的一~六星票数与等级上限自动选星挑战——消耗模式优先
三星→二星→一星；体力 ≥90 切恢复模式专打四星回体力（≤50 或四星票尽退出）。
目前只支持一只四星鬼王的普通战斗、一套阵容打所有 Boss。
## 要点
- 「鬼王票数」填 6 个数字（一星到六星各自的持有票数），缺失位按 0 处理。
- 体力消耗模型：3星≈5 / 2星≈7 / 1星≈9；体力上限 90 的取舍由 select_boss 决定。
- 鬼王召唤：点「全部|队列」→ 选对应星级鬼王 → 立即召唤 → 挑战；战斗成功后重新识别体力。
## NEEDS LIVE（超鬼王页面无任何实测素材）
页验「祸主|降临」、体力数字读数、召唤横幅与二次确认、「召唤|鬼王」「全部|队列」「挑战」
各框均为同族推断；首跑请留意日志与截图留证。"""
    FLOW_CHART = [
        ("start", "启动：活动-战斗-超鬼王"),
        ("step", "回主页 → 解析配置", "等级上限；鬼王票数 6 项（缺失按 0）"),
        ("step", "进超鬼王页面 → 读当前体力 ap"),
        ("loop", "选怪挑战循环（select_boss 没有可打对象即停）", [
            ("dec", "体力 ≥ 90?", [
                ("是", [
                    ("note", "进入恢复模式：专打四星回体力；体力 ≤50 / 四星票尽 / 等级 <4 → 退出恢复"),
                ]),
                ("否", [
                    ("note", "消耗模式：优先 3星(≈5体) → 2星(≈7体) → 1星(≈9体)，票足且不超 90 才选；低星都不满足 → 切四星恢复体力"),
                ]),
            ]),
            ("dec", "选到鬼王?", [
                ("否", [
                    ("step", "当前没有满足条件的鬼王 → 结束"),
                ]),
                ("是", [
                    ("step", "点「全部|队列」→ 选对应星级鬼王 → 立即召唤"),
                    ("step", "点「挑战」→ 等胜利横幅（战斗耗时上限）", "没确认成功 → 结束"),
                    ("step", "结算点击（两次保险）→ 该星票数 -1"),
                    ("step", "重新识别体力 → 下一轮"),
                ]),
            ]),
        ]),
        ("end", "结束"),
    ]
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "活动-战斗-超鬼王"
        self.description = "超鬼王活动爬塔，当前支持单只四星鬼王普通战斗与单套阵容挑战所有 Boss"
        self.default_config.update({
            "Ap Tickets": [0, 0, 0, 0, 0, 0],
            "Level": 4,
            "Preset Enable": False,
        })
        self.config_type.update({"Level": {"min": 1, "max": 6}})
        self.config_description.update({
            "Ap Tickets": "当前持有的鬼王票数量，按一星到六星依次填写 6 个数字，缺失的星级填 0（5/6 星暂不支持自动挑战，填了也不会消耗）",
            "Level": "自动打 1~N 星的鬼王（含 N 星；5/6 星暂不支持自动挑战）",
            "Preset Enable": "预设换队：超鬼王挑战的「队伍预设」选队出战会同时替换御魂和队伍。"
                             "面板自动选队接入中：开启后暂按当前阵容继续（换队未生效）",
        })
        # 超鬼王由票数存量与星级驱动：次数、时限、绿标都不适用；面板换队未接入，队伍名/分组名先不上界面
        self._drop_config_keys("AttackNumber", "Time Limit", "Team Name", "Group Name", "Green Enable")
        self.ap = 0
        self.one = 0
        self.two = 0
        self.three = 0
        self.four = 0
        self.level = 0
        self.battle_mode = "consume"
    def run(self):
        self._humanize_reset()
        t0 = time.time()
        try:
            self.in_home_and_back()
            self.level = int(self.config["Level"])
            # 一~六星各自的票数；个别项非法或缺失按 0 兜底
            tickets = []
            for v in (self.config.get("Ap Tickets") or [])[:6]:
                try:
                    tickets.append(max(0, int(v)))
                except (TypeError, ValueError):
                    tickets.append(0)
            tickets += [0] * (6 - len(tickets))
            # 五/六星暂不支持自动挑战（见 Level 描述），票数只取前四档
            self.one, self.two, self.three, self.four = tickets[:4]
            # 读数连败熔断计数跨 run 重置（实例被调度器复用，残留会让后续每轮
            # 首迭代就瞬间失败且永无清零机会，先例：HeroTask._no_challenge）
            self._ap_read_fails = 0
            self._warn_preset_panel_pending("超鬼王")

            if not self.page():
                self.log_warning("进入超鬼王页面失败")
                return False
            if not self.battle():
                return False
            return True
        finally:
            self.log_summary(t0, "超鬼王小结")

    def get_ap(self):
        if self.wait_ocr(match=re.compile("祸主|降临"),
                         time_out=6,
                         box=self.box_of_screen(0.08, 0.01, 0.25, 0.12),
                         raise_if_not_found=False):
            self.log_info("超鬼王页面")
        else:
            return False

        if text := self.wait_ocr(threshold=0.8,box=self.box_of_screen(0.84, 0.01, 0.97, 0.1),
                                 time_out=6):
            self.ap = self._first_int(text[0].name, 0)
            self.log_info(f"当前体力值为：{self.ap}")
            return True
        else:
            return False

    def page(self):
        self.click_rect_random((0.35, 0.35, 0.38, 0.4))
        if self.wait_ocr(match=re.compile("祸主|降临|鬼王"),
                         time_out=8,
                         box=self.box_of_screen(0.68, 0.04, 0.81, 0.41),
                         raise_if_not_found=False):
            self.sleep(2)
            self.click_rect_random((0.69, 0.06, 0.8, 0.38))
        if self.wait_ocr(match=re.compile("祸主|降临"),
                         time_out=3,
                         box=self.box_of_screen(0.08, 0.01, 0.25, 0.12),
                         raise_if_not_found=False):
            self.log_info("进入超鬼王页面")
        else:
            return False
        self.get_ap()
        return True

    def select_boss(self):
        # 进入恢复模式
        if self.battle_mode == "consume" and self.ap >= 90:
            self.battle_mode = "recover"
            self.log_info("体力消耗达到90，进入恢复模式")

        # 恢复模式退出条件
        if self.battle_mode == "recover":
            if self.ap <= 50 or self.four <= 0 or self.level < 4:
                self.battle_mode = "consume"
                self.log_info("体力恢复到阈值或四星票数耗尽，退出恢复模式")

        # 恢复模式：优先打四星（进入条件 ap>=90，退出条件 ap<=50——中间区间一律可打，
        # 原上界 ap<=90 与进入条件自相矛盾：打四星回体后 ap>90 会被误判无可打目标提前收工）
        if self.battle_mode == "recover":
            if self.four > 0:
                return 4

            return None

        # 消耗模式：优先三星、二星、一星
        costs = {3: 5, 2: 7, 1: 9}
        tickets = {
            3: self.three,
            2: self.two,
            1: self.one
        }

        for star in (3, 2, 1):
            if (
                    self.level >= star
                    and tickets[star] > 0
                    and self.ap >= costs[star]
                    and self.ap + costs[star] <= 90
            ):
                return star

        # 低星无法继续挑战，切换四星
        if self.level >= 4 and self.four > 0 and self.ap <= 90:
            self.battle_mode = "recover"
            self.log_info("低星暂时无法挑战，切换四星恢复体力")
            return 4

        return None

    def fight_boss(self, star):
        boss_features = {
            1: "Boss_One",
            2: "Boss_Two",
            3: "Boss_Three",
            4: "Boss_Four",
        }

        ticket_attrs = {
            1: "one",
            2: "two",
            3: "three",
            4: "four",
        }

        if star not in boss_features:
            return False

        attr = ticket_attrs[star]

        # 判断是否还有票
        if getattr(self, attr) <= 0:
            self.log_info(f"{star}星鬼王票数不足")
            return False
        if self.wait_ocr(match=re.compile("召唤|鬼王"),
                         time_out=15,
                         box=self.box_of_screen(0.87, 0.79, 0.98, 0.96),
                         raise_if_not_found=False):
            self.sleep(2)
            self.log_info("已识别到鬼王召唤入口，准备选择鬼王")
        if self.wait_click_ocr(match=re.compile("全部|队列"),
                               time_out=3,
                               box=self.box_of_screen(0.85, 0.68, 0.99, 0.75),
                               raise_if_not_found=False):
            self.log_info("点击鬼王选择")
        else:
            self.log_info("没有寻找到鬼王选择")

        # 1. 选择鬼王
        if self.wait_click_feature(
                boss_features[star],
                time_out=6,
                threshold=0.90,
                box=self.box_of_screen(0.25, 0.37, 0.76, 0.62),
                raise_if_not_found=False
        ):
            self.log_info(f"寻找到对应{star}星鬼王")
        else:
            self.log_info(f"未找到对应{star}星鬼王")
            return False
        self.sleep(1)

        # 2. 立即召唤
        self.click_rect_random((0.45, 0.63, 0.55, 0.68))

        # 3. 等待挑战界面
        if not self.wait_click_ocr(
                match=re.compile("挑战"),
                time_out=3,
                box=self.box_of_screen(0.87, 0.79, 0.98, 0.96),
                raise_if_not_found=False
        ):
            self.log_info("未进入挑战界面")
            return False

        self.sleep(2)
        self.log_info(f"开始挑战{star}星鬼王")

        # 4. 等待战斗成功（post_action 节流：wait 轮询无内建间隔，不加会满速空转整场战斗）
        if self.wait_feature(
                "Battle_Success",
                time_out=self.BattleTime,
                threshold=0.8,
                box=self.box_of_screen(0.29, 0.06, 0.47, 0.34),
                raise_if_not_found=False,
                post_action=lambda: self.sleep(0.3)
        ):
            self.sleep(2)
            self.click_rect_random((0.35, 0.16, 0.42, 0.27))
        else:
            self.log_info(f"{star}星鬼王战斗未确认成功")
            return False

        self.sleep(1)

        # 5. 再次尝试点击战斗成功界面
        if self.wait_feature(
                "Battle_Success",
                time_out=3,
                threshold=0.8,
                box=self.box_of_screen(0.29, 0.06, 0.47, 0.34),
                raise_if_not_found=False,
                post_action=lambda: self.sleep(0.3)
        ):
            self.click_rect_random((0.35, 0.16, 0.42, 0.27))
            self.log_info("第一次没点到")
        else:
            self.log_info("第一次点到")

        # 6. 更新剩余票数
        remaining = getattr(self, attr) - 1
        setattr(self, attr, remaining)

        self.log_info(f"{star}星鬼王战斗结束，剩余票数：{remaining}")

        # 7. 重新识别体力
        self.sleep(random.uniform(3.5, 5.5))
        if self.get_ap():
            self._ap_read_fails = 0
            self.log_info("体力识别成功")
        else:
            # 沿用旧值决策会误选星级；连续失败 3 次由 battle 循环熔断收工
            self._ap_read_fails = getattr(self, '_ap_read_fails', 0) + 1
            self.log_warning(f"体力识别失败（连续 {self._ap_read_fails}/3）："
                             f"沿用上一轮读数决策下一轮")
            self.snapshot('超鬼王-体力识别失败')
        return True

    def battle(self):
        # 退出条件：select_boss 返回 None（票数耗尽或无满足条件的星级）或单场战斗失败
        while True:
            if self._stamina_recent():
                # 召唤后体力不足弹窗已被门禁关闭；一~三星需体力、体力耗尽即收工
                # （恢复模式打四星不耗体力不会置标记，不受影响）
                return self._stamina_quit("超鬼王")
            if getattr(self, '_ap_read_fails', 0) >= 3:
                # 体力读不出来还在选星=盲打，收工交调度重试
                self.log_warning("体力连续 3 次识别失败，结束超鬼王", notify=True, screenshot=True)
                return False
            star = self.select_boss()

            if star is None:
                self.log_info("当前没有满足条件的鬼王")
                return True

            if not self.fight_boss(star):
                self.log_info(f"{star}星鬼王战斗失败")
                return False


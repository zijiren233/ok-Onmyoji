import re

from src.tasks.BaseBattleTask import BaseBattleTask


class UberBossTask(BaseBattleTask):
    COUNT_DRIVEN = False   # 按活动票数驱动，隐藏基类中的「挑战时限」配置项
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
超鬼王活动爬塔：按配置的一~六星票数与等级上限自动选星挑战——消耗模式优先
三星→二星→一星；体力 ≥90 切恢复模式专打四星回体力（≤50 或四星票尽退出）。
目前只支持一只四星鬼王的普通战斗、一套阵容打所有 Boss。
## 要点
- ApTickets 配置为 6 段（一星到六星各自票数），格式不对按全 0 处理。
- 体力消耗模型：3星≈5 / 2星≈7 / 1星≈9；体力上限 90 的取舍由 select_boss 决定。
- 鬼王召唤：点「全部|队列」→ 选对应星级鬼王 → 立即召唤 → 挑战；战斗成功后重新识别体力。"""
    FLOW_CHART = [
        ("start", "启动：活动-战斗-超鬼王"),
        ("step", "回主页 → 解析配置", "等级上限 Level；ApTickets 6 段票数（格式不对按全 0）"),
        ("step", "预设队伍切换（Preset Enable 时经式神录）"),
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
                    ("step", "点「挑战」→ 等 Battle_Success（BattleTime）", "没确认成功 → 结束"),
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
            "ApTickets":"0,0,0,0,0,0",
            "Level":4,
        })
        self.config_type.update({"Level": {"min": 1, "max": 6}})
        self.config_description.update({
            "ApTickets": "当前拥有鬼王票数量,请从一星到六星准确的填写",
            "Level": "自动打多少星以下的鬼王",
        })
        self.green = {
            1: (0.19, 0.75),
            2: (0.32, 0.68),
            3: (0.45, 0.68),
            4: (0.58, 0.71),
            5: (0.71, 0.8),
            6: (0.44, 0.86),
        }
        self.ap = 0
        self.one = 0
        self.two = 0
        self.three = 0
        self.four = 0
        self.five = 0
        self.six = 0
        self.level = 0
        self.battle_mode = "consume"
    def run(self):
        self._humanize_reset()
        self.in_home_and_back()
        self.level = int(self.config["Level"])
        self.group, self.team = self._parse_preset(self.config["Preset Team"])
        _preset = self._parse_preset(self.config["ApTickets"])
        # 配置段数不为 6 时按全 0 兜底，避免解包异常
        if len(_preset) != 6:
            self.log_warning(f"ApTickets 配置段数 {len(_preset)} 不为 6，按默认 0 处理")
            _preset = (0, 0, 0, 0, 0, 0)
        self.one, self.two, self.three, self.four, self.five, self.six = _preset
        if self.config["Preset Enable"]:
            self.SwitchSoul_by_num(self.group, self.team)

        if not self.page():
            self.log_warning("进入超鬼王页面失败")
            return False
        if not self.battle():
            return False
        return True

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
            nums = re.findall(r'\d+', text[0].name)
            self.ap = int(nums[0]) if nums else 0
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

        # 恢复模式：优先打四星
        if self.battle_mode == "recover":
            if self.ap <= 90 and self.four > 0:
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

        # 4. 等待战斗成功
        if self.wait_feature(
                "Battle_Success",
                time_out=self.BattleTime,
                threshold=0.8,
                box=self.box_of_screen(0.29, 0.06, 0.47, 0.34),
                raise_if_not_found=False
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
                raise_if_not_found=False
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
        self.sleep(4)
        if self.get_ap():
            self.log_info("体力识别成功")
        else:
            self.log_info("体力识别失败")
        return True

    def battle(self):
        # 退出条件：select_boss 返回 None（票数耗尽或无满足条件的星级）或单场战斗失败
        while True:
            star = self.select_boss()

            if star is None:
                self.log_info("当前没有满足条件的鬼王")
                return True

            if not self.fight_boss(star):
                self.log_info(f"{star}星鬼王战斗失败")
                return False


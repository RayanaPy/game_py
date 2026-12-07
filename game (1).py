import math
import random
from collections import Counter

import arcade

SCREEN_TITLE = "Platform"

SCREEN_WIDTH = 1000
SCREEN_HEIGHT = 650

# масштабирование спрайтов по сравнению с их первоначальным размером.
CHARACTER_SCALING = 1
TILE_SCALING = 0.5
COIN_SCALING = 0.5
SPRITE_PIXEL_SIZE = 128
GRID_PIXEL_SIZE = SPRITE_PIXEL_SIZE * TILE_SCALING

# Скорость движения игрока, в пикселях за кадр
PLAYER_MOVEMENT_SPEED = 8
GRAVITY = 1
PLAYER_JUMP_SPEED = 20

# Максимальная высота препятствий (в клетках) над уровнем земли.
# Прыжок игрока ~3 клетки, поэтому 2 клетки всегда можно перепрыгнуть, выбравшись из ямы.
MAX_OBSTACLE_HEIGHT = 2

# Жизни и взрыв
START_LIVES = 3
EXPLOSION_DURATION = 0.8   # сколько секунд длится взрыв
PARTICLES_COUNT = 40       # количество искр во взрыве

# Состояния игры
STATE_PLAY = "play"
STATE_EXPLODING = "exploding"
STATE_GAME_OVER = "game_over"


# Основной класс приложения
class MyGame(arcade.Window):

    # Вызываем класс и настраиваем окно
    def __init__(self):
        super().__init__(SCREEN_WIDTH, SCREEN_HEIGHT, SCREEN_TITLE, resizable=True)
        self.tile_map = None
        self.scene = None
        # Отдельная переменная, которая содержит спрайт игрока
        self.player_sprite = None
        # физический движок
        self.physics_engine = None
        # Камера, которую можно использовать для прокрутки экрана
        self.camera_sprites = None
        # Камера без прокрутки, которую можно использовать для рисования элементов графического интерфейса
        self.camera_gui = None
        # счетчик монет
        self.score = 0
        # жизни
        self.lives = START_LIVES
        # Какая клавиша нажата
        self.left_key_down = False
        self.right_key_down = False

        # Список спрайтов-бомб (находим в setup)
        self.bombs_list = None
        # состояние игры
        self.game_state = STATE_PLAY
        # данные взрыва
        self.explosion_timer = 0
        self.explosion_x = 0
        self.explosion_y = 0
        self.particles = []

    def setup(self):
        """Загружает уровень заново. Количество жизней здесь НЕ сбрасывается."""
        # Настройка камер
        self.camera_sprites = arcade.Camera(self.width, self.height)
        self.camera_gui = arcade.Camera(self.width, self.height)
        # Имя файла карты для загрузки
        map_name = ':resources:tiled_maps/level_1.json'
        # Специфические параметры слоя определяются на основе имен слоев в словаре.
        # Это заставит список спрайтов для слоя платформ использовать пространственное хеширование для обнаружения.
        layer_options = {"Platforms": {"use_spatial_hash": True}}
        self.tile_map = arcade.load_tilemap(map_name, TILE_SCALING, layer_options)
        # Инициализируйте сцену с помощью TileMap это автоматически добавит все слои
        # с карты в виде списка спрайтов в сцене в правильном порядке.
        self.scene = arcade.Scene.from_tilemap(self.tile_map)
        # Установите цвет фона
        if self.tile_map.background_color:
            arcade.set_background_color(self.tile_map.background_color)
        self.score = 0

        # Ищем слой с бомбами (по названию слоя, не зависимо от регистра)
        self.bombs_list = None
        for layer_name, sprite_list in self.tile_map.sprite_lists.items():
            if "bomb" in layer_name.lower():
                self.bombs_list = sprite_list
                break
        if self.bombs_list is None:
            print("Внимание: слой с бомбами не найден. Слои карты:",
                  list(self.tile_map.sprite_lists.keys()))

        # Делаем препятствия невысокими, чтобы нигде нельзя было застрять
        self.limit_obstacle_height()

        # Настройте игрока конкретно разместив его по этим координатам
        src = ":resources:images/animated_characters/female_adventurer/femaleAdventurer_jump.png"
        self.player_sprite = arcade.Sprite(src, CHARACTER_SCALING)
        self.player_sprite.center_x = 128
        self.player_sprite.center_y = 128
        self.scene.add_sprite("Player", self.player_sprite)

        # Создаем физический движок
        self.physics_engine = arcade.PhysicsEnginePlatformer(
            self.player_sprite, gravity_constant=GRAVITY, walls=self.scene["Platforms"])

        # Сбрасываем состояние
        self.left_key_down = False
        self.right_key_down = False
        self.particles = []
        self.explosion_timer = 0
        self.game_state = STATE_PLAY

    # ---------- Препятствия ----------

    def limit_obstacle_height(self):
        """Срезает слишком высокие башни из коробок, чтобы из любой ямы можно было выпрыгнуть.

        Карта загружена из готового файла, поэтому мы анализируем её по колонкам клеток:
        считаем высоту стопки от земли и убираем лишнее выше MAX_OBSTACLE_HEIGHT.
        Бомбы и монеты, стоявшие на срезанных коробках, опускаются на новую вершину.
        """
        grid = int(GRID_PIXEL_SIZE)

        # колонки: номер колонки -> {номер ряда: спрайт}
        columns = {}
        for sprite in self.scene["Platforms"]:
            col = int(sprite.center_x // grid)
            row = int(sprite.center_y // grid)
            columns.setdefault(col, {})[row] = sprite
        if not columns:
            return

        # самый нижний ряд карты - это земля
        base_row = min(row for rows in columns.values() for row in rows)

        # высота непрерывной стопки от земли в каждой колонке
        heights = {}
        for col, rows in columns.items():
            if base_row not in rows:
                continue  # здесь нет земли (яма) - не трогаем
            h = 1
            while base_row + h in rows:
                h += 1
            heights[col] = h
        if not heights:
            return

        # обычная высота земли - самая частая
        ground_h = Counter(heights.values()).most_common(1)[0][0]
        max_h = ground_h + MAX_OBSTACLE_HEIGHT

        # срезаем лишнее
        trimmed = {}  # колонка -> (новая высота вершины в пикселях, старая)
        for col, h in heights.items():
            if h <= max_h:
                continue
            for row in range(base_row + max_h, base_row + h):
                columns[col][row].remove_from_sprite_lists()
            trimmed[col] = ((base_row + max_h) * grid, (base_row + h) * grid)

        # опускаем бомбы и монеты, которые стояли на срезанных коробках
        extra_lists = [self.scene["Coins"]]
        if self.bombs_list is not None:
            extra_lists.append(self.bombs_list)
        for sprite_list in extra_lists:
            for sprite in sprite_list:
                col = int(sprite.center_x // grid)
                if col not in trimmed:
                    continue
                new_top, old_top = trimmed[col]
                if new_top <= sprite.bottom <= old_top + 2 * grid:
                    sprite.bottom = new_top

    # ---------- Взрыв и жизни ----------

    def start_explosion(self, bomb):
        """Запускаем взрыв на месте бомбы: бомба и игрок исчезают, отнимается жизнь."""
        self.explosion_x = bomb.center_x
        self.explosion_y = bomb.center_y
        bomb.remove_from_sprite_lists()

        # прячем игрока и останавливаем его
        self.player_sprite.alpha = 0
        self.player_sprite.change_x = 0
        self.player_sprite.change_y = 0

        # создаем искры, разлетающиеся в разные стороны
        self.particles = []
        for _ in range(PARTICLES_COUNT):
            self.particles.append({
                "angle": random.uniform(0, 2 * math.pi),
                "speed": random.uniform(80, 320),
                "size": random.uniform(4, 10),
                "color": random.choice([
                    arcade.color.ORANGE,
                    arcade.color.RED,
                    arcade.color.YELLOW,
                    arcade.color.DARK_ORANGE,
                ]),
            })

        self.explosion_timer = EXPLOSION_DURATION
        self.lives -= 1
        self.game_state = STATE_EXPLODING

    def finish_explosion(self):
        """Взрыв закончился: либо начинаем уровень заново, либо Game Over."""
        if self.lives > 0:
            self.setup()
        else:
            self.game_state = STATE_GAME_OVER

    def draw_explosion(self):
        # прогресс взрыва от 0 до 1
        progress = 1 - self.explosion_timer / EXPLOSION_DURATION
        progress = max(0.0, min(1.0, progress))
        fade = int(255 * (1 - progress))

        # яркая вспышка в центре
        radius = 20 + 90 * progress
        arcade.draw_circle_filled(self.explosion_x, self.explosion_y,
                                  radius, (255, 140, 0, fade))
        arcade.draw_circle_filled(self.explosion_x, self.explosion_y,
                                  radius * 0.5, (255, 255, 150, fade))

        # искры
        t = progress * EXPLOSION_DURATION
        for p in self.particles:
            x = self.explosion_x + math.cos(p["angle"]) * p["speed"] * t
            y = self.explosion_y + math.sin(p["angle"]) * p["speed"] * t - 300 * t * t
            color = (p["color"][0], p["color"][1], p["color"][2], fade)
            arcade.draw_circle_filled(x, y, p["size"] * (1 - progress * 0.5), color)

    # ---------- Отрисовка ----------

    def on_draw(self):
        # Очистить экран до цвета фона
        self.clear()
        # использовать игровую камеру
        self.camera_sprites.use()
        # Рисуем нашу сцену
        self.scene.draw()
        # Рисуем взрыв поверх сцены
        if self.game_state == STATE_EXPLODING:
            self.draw_explosion()

        # Активируйте камеру GUI перед рисованием
        self.camera_gui.use()
        # Счёт и жизни
        arcade.draw_text(f"Score: {self.score}", start_x=10, start_y=10,
                         color=arcade.csscolor.WHITE, font_size=18)
        arcade.draw_text(f"Lives: {self.lives}", start_x=10, start_y=self.height - 32,
                         color=arcade.csscolor.WHITE, font_size=18)

        if self.game_state == STATE_GAME_OVER:
            arcade.draw_rectangle_filled(self.width / 2, self.height / 2,
                                         self.width, 160, (0, 0, 0, 180))
            arcade.draw_text("GAME OVER", self.width / 2, self.height / 2 + 15,
                             arcade.csscolor.RED, font_size=48,
                             anchor_x="center", anchor_y="center")
            arcade.draw_text("Нажмите ENTER, чтобы начать заново",
                             self.width / 2, self.height / 2 - 35,
                             arcade.csscolor.WHITE, font_size=18,
                             anchor_x="center", anchor_y="center")

    # ---------- Управление ----------

    def update_player_speed(self):
        # Рассчитать скорость на основе нажатых клавиш
        self.player_sprite.change_x = 0

        if self.left_key_down and not self.right_key_down:
            self.player_sprite.change_x = -PLAYER_MOVEMENT_SPEED
        elif self.right_key_down and not self.left_key_down:
            self.player_sprite.change_x = PLAYER_MOVEMENT_SPEED

    # Вызывается когда нажимается клавиша
    def on_key_press(self, key, modifiers):
        # после проигрыша ENTER запускает новую игру
        if self.game_state == STATE_GAME_OVER:
            if key == arcade.key.ENTER:
                self.lives = START_LIVES
                self.setup()
            return

        # во время взрыва управление отключено
        if self.game_state != STATE_PLAY:
            return

        # прыжок
        if key == arcade.key.UP or key == arcade.key.W:
            if self.physics_engine.can_jump():
                self.player_sprite.change_y = PLAYER_JUMP_SPEED
        # лево
        elif key == arcade.key.LEFT or key == arcade.key.A:
            self.left_key_down = True
            self.update_player_speed()
        # право
        elif key == arcade.key.RIGHT or key == arcade.key.D:
            self.right_key_down = True
            self.update_player_speed()

    # Вызывается когда пользователь отпускает клавишу
    def on_key_release(self, key, modifiers):
        if self.game_state != STATE_PLAY:
            return
        if key == arcade.key.LEFT or key == arcade.key.A:
            self.left_key_down = False
            self.update_player_speed()
        elif key == arcade.key.RIGHT or key == arcade.key.D:
            self.right_key_down = False
            self.update_player_speed()

    def center_camera_to_player(self):
        # Находим где находится игрок, затем вычислите нижний левый угол от этого
        screen_center_x = self.player_sprite.center_x - (self.camera_sprites.viewport_width / 2)
        screen_center_y = self.player_sprite.center_y - (self.camera_sprites.viewport_height / 2)
        # Устанавливаем некоторые ограничения на то, как далеко мы прокручиваем
        if screen_center_x < 0:
            screen_center_x = 0
        if screen_center_y < 0:
            screen_center_y = 0
        # это центр, двигаемся к нему
        player_centered = screen_center_x, screen_center_y
        self.camera_sprites.move_to(player_centered)

    # ---------- Игровая логика ----------

    def on_update(self, delta_time):
        # Игра окончена - ничего не обновляем
        if self.game_state == STATE_GAME_OVER:
            return

        # Идёт взрыв - ждём его окончания
        if self.game_state == STATE_EXPLODING:
            self.explosion_timer -= delta_time
            if self.explosion_timer <= 0:
                self.finish_explosion()
            return

        # Перемещаем игрока с помощью физического движка
        self.physics_engine.update()

        # проверяем столкновение с бомбами
        if self.bombs_list is not None:
            bomb_hit_list = arcade.check_for_collision_with_list(
                self.player_sprite, self.bombs_list)
            if bomb_hit_list:
                self.start_explosion(bomb_hit_list[0])
                return

        # рассмотрим попадем ли мы в монеты
        coin_hit_list = arcade.check_for_collision_with_list(
            self.player_sprite, self.scene["Coins"])

        # если попали в монету, удаляем ее и прибавляем к счету
        for coin in coin_hit_list:
            coin.remove_from_sprite_lists()
            self.score += 1

        # Расположите камеру
        self.center_camera_to_player()

    # изменение размера окна
    def on_resize(self, width, height):
        self.camera_sprites.resize(int(width), int(height))
        self.camera_gui.resize(int(width), int(height))


# основная функция
def main():
    window = MyGame()
    window.setup()
    arcade.run()


if __name__ == '__main__':
    main()

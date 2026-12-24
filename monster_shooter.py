import math
import os

import pygame

FPS = 60
GROUND_COLOR = (112, 100, 84)
SOLDIER_SHEET = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "assets", "soldier_walk.png")


class Player:
    FRAME_SIZE = 96         # each frame of the spritesheet is 96x96
    FRAME_COUNT = 8
    PIXELS_PER_FRAME = 10   # distance walked per animation frame
    RADIUS = 28             # keeps the body inside the window

    def __init__(self):
        self.x = 400
        self.y = 300
        self.angle = 0      # degrees, counterclockwise; 0 faces right
        self.speed = 5      # pixels per update
        self.turn_speed = 4 # degrees per update

        # Needs the display to exist, so create the Player after set_mode()
        sheet = pygame.image.load(SOLDIER_SHEET).convert_alpha()
        size = self.FRAME_SIZE
        self.frames = [sheet.subsurface((i * size, 0, size, size))
                       for i in range(self.FRAME_COUNT)]
        self.anim = 0.0     # position in the walk cycle, in frames

    def update(self):
        keys = pygame.key.get_pressed()
        left = keys[pygame.K_LEFT] or keys[pygame.K_a]
        right = keys[pygame.K_RIGHT] or keys[pygame.K_d]
        up = keys[pygame.K_UP] or keys[pygame.K_w]
        down = keys[pygame.K_DOWN] or keys[pygame.K_s]
        shift = keys[pygame.K_LSHIFT] or keys[pygame.K_RSHIFT]

        # Left/right turn the player, or sidestep while shift is held
        sidestep = 0
        if shift:
            sidestep = right - left
        else:
            self.angle = (self.angle + (left - right) * self.turn_speed) % 360

        # Movement is relative to the way the player faces: x is forward,
        # y is to their right
        move = pygame.Vector2(up - down, sidestep)
        if move:
            move.scale_to_length(self.speed)    # diagonals aren't faster
        backing_up = move.x < 0
        move.rotate_ip(-self.angle)

        old_x, old_y = self.x, self.y
        width, height = pygame.display.get_surface().get_size()
        self.x = pygame.math.clamp(self.x + move.x, self.RADIUS, width - self.RADIUS)
        self.y = pygame.math.clamp(self.y + move.y, self.RADIUS, height - self.RADIUS)

        # Animate by the distance actually covered, so the feet match the ground
        walked = math.hypot(self.x - old_x, self.y - old_y)
        if walked:
            step = walked / self.PIXELS_PER_FRAME
            if backing_up:
                step = -step    # backing up: play the walk in reverse
            self.anim = (self.anim + step) % self.FRAME_COUNT
        else:
            self.anim = 0.0     # frame 0 is the standing pose

    def draw(self, screen):
        frame = self.frames[int(self.anim) % self.FRAME_COUNT]
        image = pygame.transform.rotate(frame, self.angle)
        # Rotating changes the image size, so re-center it on the player
        screen.blit(image, image.get_rect(center=(self.x, self.y)))


def main():
    pygame.init()

    screen = pygame.display.set_mode((800, 600))
    pygame.display.set_caption("Monster Shooter")
    clock = pygame.time.Clock()
    sprites = [Player()]    # drawn in order, so later sprites appear on top

    running = True
    while running:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False

        for sprite in sprites:
            sprite.update()

        screen.fill(GROUND_COLOR)
        for sprite in sprites:
            sprite.draw(screen)
        pygame.display.flip()
        clock.tick(FPS)

    pygame.quit()

main()
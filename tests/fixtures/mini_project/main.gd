class_name Main
extends Node2D

signal health_changed(new_health: int)

@export var speed: float = 200.0
@export var max_health: int = 100

const TILE_SIZE := 16

func _ready() -> void:
	pass

func take_damage(amount: int) -> void:
	pass

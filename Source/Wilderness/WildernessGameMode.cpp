#include "WildernessGameMode.h"

#include "WildernessCharacter.h"

AWildernessGameMode::AWildernessGameMode()
{
	DefaultPawnClass = AWildernessCharacter::StaticClass();
}

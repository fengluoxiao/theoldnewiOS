#pragma once
#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>
#include <stdint.h>
BOOL ONImportedMediaEnabled(void);
NSDictionary *ONImportedQuery(int32_t kind, int32_t grouping, NSData *predicates, int32_t fields);
id ONImportedProperty(uint64_t identifier, NSString *key);
NSDictionary *ONImportedPlayerSnapshot(int32_t kind);
int32_t ONImportedPlayerCommand(int32_t kind, int32_t command, double value, const uint64_t *ids, uint32_t count);
id ONImportedPlayerNotificationObject(int32_t kind);
NSDictionary *ONImportedLibrarySnapshot(void);
UIImage *ONImportedArtwork(uint64_t identifier, CGSize size);
void ONImportedEndGuest(void);

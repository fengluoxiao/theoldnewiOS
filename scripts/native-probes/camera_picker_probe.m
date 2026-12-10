// CI-only native image source. This tests photo transfer, NOT camera hardware.
void *oldnewios_ci_camera_picker_event(uint32_t *length) {
    UIGraphicsImageRendererFormat *format = [UIGraphicsImageRendererFormat defaultFormat];
    format.scale = 1;
    UIGraphicsImageRenderer *renderer = [[UIGraphicsImageRenderer alloc] initWithSize:CGSizeMake(3, 2) format:format];
    UIImage *image = [renderer imageWithActions:^(UIGraphicsImageRendererContext *context) {
        [UIColor.redColor setFill]; UIRectFill(CGRectMake(0, 0, 3, 2));
    }];
    UIImage *oriented = [UIImage imageWithCGImage:image.CGImage scale:1 orientation:UIImageOrientationLeft];
    NSMutableDictionary *record = [@{@"mediaType":@"public.image", @"crop":@[@0.0,@0.0,@3.0,@2.0]} mutableCopy];
    addImage(record, @"original", oriented); addImage(record, @"edited", image);
    NSData *data = encodeEvent(record);
    void *bytes = malloc(data.length);
    memcpy(bytes, data.bytes, data.length); *length = (uint32_t)data.length;
    return bytes;
}
int32_t oldnewios_ci_native_picker_capability(int32_t query, int32_t device) {
    if (query == 0) return [UIImagePickerController isSourceTypeAvailable:UIImagePickerControllerSourceTypeCamera];
    if (query == 1) return [UIImagePickerController isCameraDeviceAvailable:device];
    if (query == 2) return [UIImagePickerController isFlashAvailableForCameraDevice:device];
    return [[UIImagePickerController availableCaptureModesForCameraDevice:device] containsObject:@0];
}

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}
android {
    namespace = "com.stg.marketsync"
    compileSdk = 35
    defaultConfig {
        applicationId = "com.stg.marketsync"
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "0.1.0"
    }
}
dependencies {
    testImplementation("junit:junit:4.13.2")
}

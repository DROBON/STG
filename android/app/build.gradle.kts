plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}
android {
    namespace = "com.stg.marketsync"
    compileSdk = 35
    // AGP defaults Java to 1.8 while Kotlin uses the JDK target; keep them aligned.
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
    defaultConfig {
        applicationId = "com.stg.marketsync"
        minSdk = 26
        targetSdk = 35
        versionCode = 5
        versionName = "0.5.0"
    }
}
dependencies {
    testImplementation("junit:junit:4.13.2")
}

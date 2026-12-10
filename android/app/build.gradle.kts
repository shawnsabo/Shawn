plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.plugin.compose")
}

android {
    namespace = "com.cctr.export"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.cctr.export"
        minSdk = 26
        targetSdk = 36
        versionCode = 12
        versionName = "5.5.0"

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    val releaseStorePath = System.getenv("CCTR_KEYSTORE_PATH")?.takeIf { it.isNotBlank() && file(it).isFile }
    signingConfigs {
        if (releaseStorePath != null) {
            create("releaseEnv") {
                storeFile = file(releaseStorePath)
                storePassword = System.getenv("CCTR_KEYSTORE_PASS") ?: ""
                keyAlias = System.getenv("CCTR_KEY_ALIAS") ?: ""
                keyPassword = System.getenv("CCTR_KEY_PASS") ?: ""
            }
        }
    }

    buildTypes {
        release {
            signingConfig = if (releaseStorePath != null) signingConfigs.getByName("releaseEnv") else signingConfigs.getByName("debug")
            isDebuggable = false
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    buildFeatures {
        compose = true
    }

    androidResources {
        noCompress += listOf("onnx")
    }

    packaging {
        resources {
            excludes += "/META-INF/{AL2.0,LGPL2.1}"
        }
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.16.0")
    implementation("androidx.activity:activity-compose:1.10.1")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.9.0")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.9.0")

    implementation(platform("androidx.compose:compose-bom:2025.05.00"))
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-graphics")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")

    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.10.1")
    implementation("com.microsoft.onnxruntime:onnxruntime-android:1.21.0")
    implementation("com.tom-roush:pdfbox-android:2.0.27.0")

    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20250107")
}
